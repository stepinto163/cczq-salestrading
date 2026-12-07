"""纯Python真实GW传输；不启动桥接进程，不加载客户端DLL。"""
import json
import threading
import time
import uuid
from decimal import Decimal

from .gateway_wire import ConsoleGateway, GatewayApiError


class TransportError(RuntimeError):
    pass


class Gateway:
    def __init__(self, settings, account, evidence):
        self.evidence = evidence
        self._messages = []
        self._push_error = None
        self._push_lock = threading.Lock()
        self._subscribed = set()
        self._push_limit = settings.get("pushBufferLimit", 5000)
        if type(self._push_limit) is not int or not 1 <= self._push_limit <= 5000:
            raise ValueError("pushBufferLimit必须在1..5000之间")
        self.client = ConsoleGateway(timeout=settings.get("timeoutSeconds", 12),
                                     gzip_enabled=True, use_ssl=settings.get("tls", False))
        try:
            self.client.login(settings["host"], settings["port"], account["username"], account["password"])
        except Exception as error:
            self.client.disconnect()
            raise TransportError("GW登录失败：" + str(error)) from error

    def request(self, topic, body, server=None):
        def encode(value):
            if isinstance(value, Decimal):
                return str(value)
            raise TypeError("不支持的请求值类型：" + type(value).__name__)
        payload = json.loads(json.dumps(body, default=encode, allow_nan=False))
        payload.setdefault("requestId", "HL-" + uuid.uuid4().hex)
        server = server or ("NotificationSvr" if topic.startswith("ficc.notification.") else "QuoteSvr")
        start = time.monotonic()
        try:
            reply = self.client.request(server, topic, payload)
        except (GatewayApiError, OSError, ValueError) as error:
            raise TransportError(str(error)) from error
        self.evidence({"kind": "requestReply", "topic": topic, "request": payload,
                       "reply": reply, "elapsedMs": round((time.monotonic() - start) * 1000, 2)})
        if not isinstance(reply, dict):
            raise TransportError("GW返回不是JSON对象")
        return reply

    def data(self, topic, body, server=None):
        reply = self.request(topic, body, server)
        if reply.get("Code") != "0000":
            raise AssertionError(topic + ": " + str(reply))
        return reply.get("Data", {})

    def _receive(self, topic, content):
        with self._push_lock:
            try:
                message = json.loads(content) if isinstance(content, str) else content
                if not isinstance(message, dict):
                    raise ValueError("推送正文不是JSON对象")
                if len(self._messages) >= self._push_limit:
                    raise ValueError("推送缓冲溢出，证据不完整")
                self._messages.append({"topic": topic, "message": message})
            except (ValueError, TypeError) as error:
                self._push_error = str(error)

    def subscribe(self, topic):
        if topic in self._subscribed:
            return {"Code": "0000"}
        # 先登记回调，避免ACK前的首条推送丢失；业务拒绝则撤回登记。
        self.client._subscriptions[topic] = self._receive
        try:
            reply = json.loads(self.client.requestSync("gateway", "subscribe", topic))
            if not isinstance(reply, dict) or reply.get("Code") != "0000":
                raise TransportError("网关未确认订阅：" + str(reply))
            self._subscribed.add(topic)
            return reply
        except Exception:
            self.client._subscriptions.pop(topic, None)
            raise

    def drain(self):
        with self._push_lock:
            if self._push_error:
                raise TransportError(self._push_error)
            messages, self._messages = self._messages, []
        if messages:
            self.evidence({"kind": "push", "messages": messages})
        return messages

    def close(self):
        self.client.disconnect()
