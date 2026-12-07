"""FICC单文件控制台。
传输实现来源：dps-api-java/python/gateway_api.py（用户已有实现）。
原件SHA256：3a99b671b3af6db072ee0c8c499e8d0cc2a388bf15c8ad3e7fe284d01e8847a8
下方保留原传输代码；FICC适配与控制台在文件末尾，不改上游仓库。
"""
import gzip
import json
import logging
import socket
import ssl
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional, Union


logger = logging.getLogger(__name__)


class Cmd:
    CONNECT = 0
    CLOSE = 1
    HEARTBEAT = 2
    SEND = 3


class Format:
    REQUEST = 0
    REPLY = 1
    NOTIFY = 2
    SEND = 3


HEADER_LENGTH = 20
DEFAULT_WAIT_TIME = 30.0
HEART_INTERVAL = 10.0


@dataclass
class Proto:
    packet_len: int = HEADER_LENGTH
    header_len: int = HEADER_LENGTH
    cmd: int = 0
    format: int = 0
    seq: int = 0
    session_id: str = ""
    body: Optional[bytes] = None


class GatewayApiError(Exception):
    pass


class GateWayApi:
    def __init__(
        self,
        *,
        timeout: float = DEFAULT_WAIT_TIME,
        use_ssl: bool = False,
        gzip_enabled: bool = False,
        verify_ssl: bool = True,
    ):
        self.timeout = timeout
        self.use_ssl = use_ssl
        self.gzip_enabled = gzip_enabled
        self.verify_ssl = verify_ssl

        self._sock: Optional[socket.socket] = None
        self._seq = 0
        self._seq_lock = threading.Lock()
        self._send_lock = threading.Lock()

        self._pending: Dict[int, "_PendingRequest"] = {}
        self._pending_lock = threading.Lock()
        self._subscriptions: Dict[str, Callable[[str, str], None]] = {}

        self._sid = ""
        self._connected = False
        self._logged_in = False
        self._stop = threading.Event()
        self._reader_thread: Optional[threading.Thread] = None
        self._heartbeat_thread: Optional[threading.Thread] = None
        self._last_received = time.time()

    def connect(self, host: str, port: int, userName: str, pwd: str) -> str:
        raw_sock = socket.create_connection((host, port), timeout=self.timeout)
        if self.use_ssl:
            context = ssl.create_default_context()
            if not self.verify_ssl:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            raw_sock = context.wrap_socket(raw_sock, server_hostname=host)

        self._sock = raw_sock
        self._connected = True
        self._stop.clear()
        self._start_reader()

        proto = self._request_proto(
            Cmd.CONNECT,
            Format.REQUEST,
            self._sid,
            {"userName": userName, "pwd": pwd},
            timeout=self.timeout,
        )
        self._sid = proto.session_id
        self._logged_in = bool(self._sid)
        if not self._logged_in:
            raise GatewayApiError("login failed: server returned an empty session id")

        self._start_heartbeat()
        return self._decode_body(proto)

    def requestSync(
        self,
        serverName: str,
        method: str,
        content: str,
        timeout: Optional[float] = None,
    ) -> str:
        self._require_login()
        proto = self._request_proto(
            Cmd.SEND,
            Format.REQUEST,
            self._sid,
            {"serverName": serverName, "method": method, "content": content},
            timeout=timeout or self.timeout,
        )
        return self._decode_body(proto)

    def subscribe(
        self,
        serverName: str,
        topic: str,
        message: Union[Callable[[str, str], None], object],
    ) -> bool:
        self._require_login()
        result = self.requestSync(serverName, "subscribe", topic)
        if not result:
            return False

        self._subscriptions[topic] = self._normalize_message_callback(message)
        return True

    def disconnect(self) -> None:
        self._connected = False
        self._logged_in = False
        self._stop.set()

        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

        with self._pending_lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for request in pending:
            request.error = GatewayApiError("connection closed")
            request.event.set()

    def isConnected(self) -> bool:
        return self._connected

    def isLogin(self) -> bool:
        return self._logged_in

    def _request_proto(
        self,
        cmd: int,
        fmt: int,
        session_id: str,
        body_obj: Optional[dict],
        *,
        timeout: float,
    ) -> Proto:
        seq = self._next_seq()
        body = None if body_obj is None else json.dumps(body_obj, separators=(",", ":")).encode("utf-8")
        proto = Proto(cmd=cmd, format=fmt, seq=seq, session_id=session_id, body=body)
        pending = _PendingRequest()

        with self._pending_lock:
            self._pending[seq] = pending
        try:
            self._send_proto(proto)
            if not pending.event.wait(timeout):
                raise TimeoutError(f"request timeout: seq={seq}")
            if pending.error is not None:
                raise pending.error
            if pending.proto is None:
                raise GatewayApiError(f"empty response: seq={seq}")
            return pending.proto
        finally:
            with self._pending_lock:
                self._pending.pop(seq, None)

    def _send_proto(self, proto: Proto) -> None:
        sock = self._sock
        if sock is None:
            raise GatewayApiError("not connected")

        session_bytes = proto.session_id.encode("utf-8")
        body = proto.body
        if self.gzip_enabled and body is not None:
            body = gzip.compress(body)

        packet_len = HEADER_LENGTH + len(session_bytes) + (len(body) if body else 0)
        header = struct.pack(
            ">ihihi",
            packet_len,
            HEADER_LENGTH,
            proto.cmd,
            proto.format,
            proto.seq,
        )
        frame = header + struct.pack(">i", len(session_bytes)) + session_bytes
        if body:
            frame += body

        with self._send_lock:
            sock.sendall(frame)

    def _read_loop(self) -> None:
        while not self._stop.is_set():
            try:
                proto = self._read_proto()
                if proto is None:
                    break
                self._last_received = time.time()
                self._handle_proto(proto)
            except Exception as exc:
                if not self._stop.is_set():
                    self._fail_pending(exc)
                break
        self._connected = False
        self._logged_in = False

    def _read_proto(self) -> Optional[Proto]:
        header = self._recv_exact(HEADER_LENGTH)
        if header is None:
            return None

        packet_len, header_len, cmd, fmt, seq, sid_len = struct.unpack(">ihihii", header)
        if packet_len < HEADER_LENGTH or sid_len < 0 or sid_len > packet_len - HEADER_LENGTH:
            raise GatewayApiError(f"invalid frame: packet_len={packet_len}, sid_len={sid_len}")

        sid_bytes = self._recv_exact(sid_len) if sid_len else b""
        if sid_bytes is None:
            return None

        body_len = packet_len - HEADER_LENGTH - sid_len
        body = self._recv_exact(body_len) if body_len else None
        if body is None and body_len:
            return None
        if self.gzip_enabled and body is not None:
            body = gzip.decompress(body)

        return Proto(
            packet_len=packet_len,
            header_len=header_len,
            cmd=cmd,
            format=fmt,
            seq=seq,
            session_id=sid_bytes.decode("utf-8"),
            body=body,
        )

    def _recv_exact(self, size: int) -> Optional[bytes]:
        sock = self._sock
        if sock is None:
            return None

        chunks = bytearray()
        while len(chunks) < size:
            chunk = sock.recv(size - len(chunks))
            if not chunk:
                return None
            chunks.extend(chunk)
        return bytes(chunks)

    def _handle_proto(self, proto: Proto) -> None:
        if proto.format == Format.REPLY or proto.cmd == Cmd.CONNECT:
            with self._pending_lock:
                pending = self._pending.get(proto.seq)
            if pending is not None:
                pending.proto = proto
                pending.event.set()
            return

        if proto.format == Format.NOTIFY and proto.body:
            notify = json.loads(proto.body.decode("utf-8"))
            topic = notify.get("topic", "")
            content = notify.get("content", "")
            callback = self._subscriptions.get(topic)
            if callback is not None:
                try:
                    callback(topic, content)
                except Exception:
                    logger.exception("gateway subscription callback failed: topic=%s", topic)

    def _heartbeat_loop(self) -> None:
        while not self._stop.wait(1.0):
            if not self._logged_in or not self._sid:
                continue
            if time.time() - self._last_received > HEART_INTERVAL:
                try:
                    self._send_proto(Proto(cmd=Cmd.HEARTBEAT, format=Format.SEND, seq=self._next_seq(), session_id=self._sid))
                except Exception:
                    self.disconnect()
                    return

    def _start_reader(self) -> None:
        self._reader_thread = threading.Thread(target=self._read_loop, name="gateway-reader", daemon=True)
        self._reader_thread.start()

    def _start_heartbeat(self) -> None:
        self._heartbeat_thread = threading.Thread(target=self._heartbeat_loop, name="gateway-heartbeat", daemon=True)
        self._heartbeat_thread.start()

    def _next_seq(self) -> int:
        with self._seq_lock:
            self._seq += 1
            if self._seq >= 2_147_483_647:
                self._seq = 1
            return self._seq

    def _decode_body(self, proto: Proto) -> str:
        if not proto.body:
            return ""
        return proto.body.decode("utf-8")

    def _require_login(self) -> None:
        if not self._connected or not self._logged_in:
            raise GatewayApiError("not logged in")

    def _fail_pending(self, exc: Exception) -> None:
        with self._pending_lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for request in pending:
            request.error = exc
            request.event.set()

    @staticmethod
    def _normalize_message_callback(message: Union[Callable[[str, str], None], object]) -> Callable[[str, str], None]:
        if callable(message):
            return message
        on_message = getattr(message, "onMessage", None)
        if callable(on_message):
            return on_message
        on_message = getattr(message, "on_message", None)
        if callable(on_message):
            return on_message
        raise TypeError("message must be callable or expose onMessage(topic, content)")


@dataclass
class _PendingRequest:
    event: threading.Event = field(default_factory=threading.Event)
    proto: Optional[Proto] = None
    error: Optional[Exception] = None



import uuid

class ConsoleGateway(GateWayApi):
    """保持原有线协议，补齐交互长连接的空闲与断线清理。"""

    def _recv_exact(self, size):
        sock = self._sock
        if sock is None:
            return None
        chunks = bytearray()
        while len(chunks) < size and not self._stop.is_set():
            try:
                chunk = sock.recv(size - len(chunks))
            except socket.timeout:
                # 用户在控制台思考时允许空闲；具体请求仍由pending超时控制。
                continue
            if not chunk:
                return None
            chunks.extend(chunk)
        return bytes(chunks) if len(chunks) == size else None

    def _read_loop(self):
        try:
            super()._read_loop()
        finally:
            # EOF也要唤醒等待请求，不能一直等到请求超时。
            self.disconnect()

    def _request_proto(self, *args, **kwargs):
        try:
            return super()._request_proto(*args, **kwargs)
        except (TimeoutError, OSError):
            self.disconnect()
            raise GatewayApiError("连接中断或请求超时，未自动重发；写请求请先核对服务端结果")

    def login(self, host, port, username, password):
        try:
            reply = json.loads(self.connect(host, port, username, password))
            if reply.get("Code") not in ("0000", "0001") or not self.isLogin():
                raise GatewayApiError("登录失败：" + str(reply.get("Msg", reply.get("Code"))))
        except BaseException:
            self.disconnect()
            raise

    def request(self, service, topic, body):
        if not service.strip() or not topic.strip() or not isinstance(body, dict):
            raise ValueError("服务和topic不能为空，正文必须是JSON对象")
        payload = dict(body)
        payload.setdefault("requestId", "PY-" + uuid.uuid4().hex)
        content = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        return json.loads(self.requestSync(service, topic, content))

