"""本机TCP协议故障注入；不冒充GW/业务端到端验收。"""
import gzip
import json
import socket
import struct
import threading
import time
import unittest
from decimal import Decimal
from cgws_ficc_tests.gateway_wire import ConsoleGateway, GatewayApiError
from cgws_ficc_tests.transport import Gateway, TransportError

class WireServer:
    def __init__(self, mode="normal"):
        self.mode = mode
        self.count = 0
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.connection = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def exact(self, size):
        result = b""
        while len(result) < size:
            piece = self.connection.recv(size - len(result))
            if not piece:
                raise EOFError()
            result += piece
        return result

    def run(self):
        try:
            self.connection, _ = self.sock.accept()
            while True:
                length, header, command, fmt, seq, sid_length = struct.unpack(">ihihii", self.exact(20))
                assert header == 20 and fmt in (0, 3)
                self.exact(sid_length)
                body = self.exact(length - 20 - sid_length)
                request = json.loads(gzip.decompress(body)) if body else {}
                if command == 0:
                    sid = b"" if self.mode == "badlogin" else b"session"
                    reply = {"Code": "1001" if self.mode == "badlogin" else "0001", "sid": sid.decode()}
                elif command == 2:
                    continue
                else:
                    self.count += 1
                    if self.mode == "eof":
                        return
                    if self.mode == "timeout":
                        continue
                    sid = b"session"
                    if request["method"] == "subscribe":
                        if self.mode in ("early-push", "bad-push", "overflow"):
                            text = "not-json" if self.mode == "bad-push" else json.dumps({"sequence": 1})
                            notification = json.dumps({"topic": request["content"], "content": text}).encode()
                            compressed = gzip.compress(notification)
                            frame = struct.pack(">ihihii", 20+len(sid)+len(compressed), 20, 3, 2, 0, len(sid))+sid+compressed
                            self.connection.sendall(frame)
                            if self.mode == "overflow":
                                self.connection.sendall(frame)
                        reply = {"Code": "1001" if self.mode == "denied" else "0000"}
                    else:
                        reply = {"Code": "0000", "Data": json.loads(request["content"]), "topic": request["method"]}
                encoded = gzip.compress(json.dumps(reply, ensure_ascii=False).encode())
                frame = struct.pack(">ihihii", 20 + len(sid) + len(encoded), 20, command, 1, seq, len(sid)) + sid + encoded
                # 刻意拆包，验证不能假定一次recv等于完整帧。
                for start in range(0, len(frame), 13):
                    self.connection.sendall(frame[start:start + 13])
        except (OSError, EOFError):
            pass
        finally:
            if self.connection:
                self.connection.close()

    def close(self):
        if self.connection:
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.connection.close()
        self.sock.close()
        self.thread.join(timeout=1)


class WireTests(unittest.TestCase):
    def connect(self, mode="normal", timeout=1):
        server = WireServer(mode)
        self.addCleanup(server.close)
        client = ConsoleGateway(timeout=timeout, gzip_enabled=True)
        self.addCleanup(client.disconnect)
        client.login("127.0.0.1", server.port, "tester", "password")
        return client, server

    def test_fragmented_gzip_response_and_original_values(self):
        client, _ = self.connect()
        body = {"requestId": "keep", "text": "邮储银行", "value": "x" * 70000}
        reply = client.request("QuoteSvr", "any.topic", body)
        self.assertEqual(reply["Data"], body)

    def test_missing_request_id_generated_without_input_change(self):
        client, _ = self.connect()
        body = {}
        result = client.request("QuoteSvr", "topic", body)
        self.assertEqual(body, {})
        self.assertTrue(result["Data"]["requestId"].startswith("PY-"))

    def test_eof_wakes_pending(self):
        client, _ = self.connect("eof", 5)
        start = time.monotonic()
        with self.assertRaises(GatewayApiError):
            client.request("QuoteSvr", "topic", {})
        self.assertLess(time.monotonic() - start, 2)

    def test_timeout_closes_without_retry(self):
        client, server = self.connect("timeout", .2)
        with self.assertRaises(GatewayApiError):
            client.request("QuoteSvr", "topic", {})
        self.assertFalse(client.isConnected())
        self.assertEqual(server.count, 1)

    def test_idle_longer_than_socket_timeout(self):
        client, _ = self.connect(timeout=.2)
        time.sleep(.5)
        self.assertEqual(client.request("QuoteSvr", "topic", {})["Code"], "0000")

    def test_rejected_login(self):
        with self.assertRaises(GatewayApiError):
            self.connect("badlogin")



class NativeTransportTests(unittest.TestCase):
    def connect(self, mode="normal", limit=5000):
        server = WireServer(mode)
        self.addCleanup(server.close)
        events = []
        client = Gateway({"host":"127.0.0.1", "port":server.port, "timeoutSeconds":1, "pushBufferLimit":limit},
                         {"username":"tester", "password":"password"}, events.append)
        self.addCleanup(client.close)
        return client, server, events

    def test_wrapper_evidence_and_request_id(self):
        client, server, events = self.connect()
        body = {"requestId":"keep", "quantity":Decimal("10")}
        self.assertEqual({"requestId":"keep", "quantity":"10"}, client.data("ficc.quote.query", body))
        self.assertEqual("keep", events[0]["request"]["requestId"])
        self.assertEqual(1, server.count)

    def test_push_before_subscribe_ack_is_not_lost(self):
        client, server, events = self.connect("early-push")
        client.subscribe("topic")
        client.subscribe("topic")
        self.assertEqual(1, server.count)
        self.assertEqual([{"topic":"topic", "message":{"sequence":1}}], client.drain())
        self.assertEqual([], client.drain())

    def test_subscribe_business_denial(self):
        client, _, _ = self.connect("denied")
        with self.assertRaises(TransportError):
            client.subscribe("topic")
        self.assertNotIn("topic", client.client._subscriptions)

    def test_invalid_push_is_not_silent(self):
        client, _, _ = self.connect("bad-push")
        client.subscribe("topic")
        with self.assertRaises(TransportError):
            client.drain()

    def test_overflow_is_not_success(self):
        client, _, _ = self.connect("overflow", 1)
        client.subscribe("topic")
        with self.assertRaises(TransportError):
            client.drain()
