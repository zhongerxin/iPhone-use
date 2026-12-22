"""Loopback-only RFC 6455 WebSocket bridge for 60fps binary JPEG frames and direct fast-touch input.

Pure Python standard library (zero third-party dependencies). Binds only to 127.0.0.1
on an OS-assigned ephemeral port and requires a per-process 256-bit token.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import socket
import struct
import threading
import time
from urllib.parse import parse_qs, urlsplit

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_HTTP_HEADER = 8192
MAX_WS_CLIENT_FRAME = 65536


def _ws_pack(opcode: int, payload: bytes) -> bytes:
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


def _recv_exact(conn: socket.socket, count: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < count:
        part = conn.recv(count - len(chunks))
        if not part:
            raise EOFError("socket closed")
        chunks.extend(part)
    return bytes(chunks)


def _ws_read_frame(conn: socket.socket):
    first, second = _recv_exact(conn, 2)
    opcode = first & 0x0F
    masked = bool(second & 0x80)
    length = second & 0x7F
    if length == 126:
        (length,) = struct.unpack("!H", _recv_exact(conn, 2))
    elif length == 127:
        (length,) = struct.unpack("!Q", _recv_exact(conn, 8))
    if not masked or length > MAX_WS_CLIENT_FRAME:
        raise ValueError("invalid client frame")
    mask = _recv_exact(conn, 4)
    raw = bytearray(_recv_exact(conn, length)) if length else bytearray()
    for i in range(length):
        raw[i] ^= mask[i & 3]
    return opcode, bytes(raw)


class LiveScreenServer:
    """Pushes raw JPEG frames immediately from ScreenHub and dispatches low-latency pointer input."""

    def __init__(self, screen, command_handler):
        self.screen = screen
        self.command_handler = command_handler
        self.token = secrets.token_urlsafe(32)
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self._sock.settimeout(0.5)
        self.port = self._sock.getsockname()[1]
        self._clients_lock = threading.Lock()
        self._clients: set[socket.socket] = set()
        self.accept_count = 0
        self.handshake_count = 0
        self.frames_pushed = 0
        self.commands_handled = 0
        self._thread = threading.Thread(target=self._accept_loop, name="wda-live-ws", daemon=True)
        self._thread.start()

    @property
    def origin(self) -> str:
        return f"ws://127.0.0.1:{self.port}"

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}/ws?token={self.token}"

    def stats(self) -> dict:
        with self._clients_lock:
            active = len(self._clients)
        return {
            "ws_port": self.port,
            "ws_accepts": self.accept_count,
            "ws_handshakes": self.handshake_count,
            "ws_clients": active,
            "ws_frames_pushed": self.frames_pushed,
            "ws_commands": self.commands_handled,
        }

    def close(self):
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        with self._clients_lock:
            clients = list(self._clients)
            self._clients.clear()
        for conn in clients:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            if addr[0] != "127.0.0.1":
                conn.close()
                continue
            self.accept_count += 1
            threading.Thread(target=self._handle_client, args=(conn,), name="wda-live-client", daemon=True).start()

    def _handshake(self, conn: socket.socket) -> bool:
        conn.settimeout(3.0)
        buf = bytearray()
        while b"\r\n\r\n" not in buf:
            if len(buf) >= MAX_HTTP_HEADER:
                return False
            chunk = conn.recv(4096)
            if not chunk:
                return False
            buf.extend(chunk)
        head = bytes(buf[: buf.index(b"\r\n\r\n")]).decode("latin-1", errors="replace")
        lines = head.split("\r\n")
        if not lines:
            return False
        parts = lines[0].split(" ")
        if len(parts) < 2 or parts[0] != "GET":
            return False
        parsed = urlsplit(parts[1])
        if parsed.path != "/ws":
            return False
        query_tokens = parse_qs(parsed.query).get("token", [])
        if len(query_tokens) != 1 or not hmac.compare_digest(query_tokens[0], self.token):
            conn.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            return False
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        key = headers.get("sec-websocket-key")
        if headers.get("upgrade", "").lower() != "websocket" or not key:
            conn.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            return False
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
        conn.sendall(
            (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("ascii")
        )
        return True

    def _handle_client(self, conn: socket.socket):
        closed = threading.Event()
        send_lock = threading.Lock()

        def send_ws(opcode: int, payload: bytes) -> bool:
            if closed.is_set() or self._stop.is_set():
                return False
            frame = _ws_pack(opcode, payload)
            try:
                with send_lock:
                    conn.sendall(frame)
                return True
            except OSError:
                closed.set()
                return False

        def send_json(obj: dict) -> bool:
            return send_ws(0x1, json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if not self._handshake(conn):
                return
            self.handshake_count += 1
            conn.settimeout(30.0)
            with self._clients_lock:
                self._clients.add(conn)

            sender = threading.Thread(
                target=self._push_frames, args=(closed, send_ws, send_json), name="wda-live-push", daemon=True
            )
            sender.start()

            while not closed.is_set() and not self._stop.is_set():
                try:
                    opcode, payload = _ws_read_frame(conn)
                except socket.timeout:
                    send_ws(0x9, b"")
                    continue
                if opcode == 0x8:  # Close
                    break
                if opcode == 0x9:  # Ping
                    send_ws(0xA, payload[:125])
                    continue
                if opcode == 0xA:  # Pong
                    continue
                if opcode != 0x1:
                    continue
                try:
                    msg = json.loads(payload.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    continue
                if not isinstance(msg, dict):
                    continue
                mtype = msg.get("type")
                if mtype == "ping":
                    send_json({"type": "pong"})
                    continue
                if mtype in ("tap", "drag", "action"):
                    self._dispatch_command(msg, send_json)
        except (OSError, EOFError, ValueError):
            pass
        finally:
            closed.set()
            with self._clients_lock:
                self._clients.discard(conn)
            try:
                conn.close()
            except OSError:
                pass

    def _dispatch_command(self, msg: dict, send_json):
        self.commands_handled += 1
        cmd_id = msg.get("id")
        started = time.perf_counter()
        try:
            result = self.command_handler(msg)
            reply = {"type": "ack", "id": cmd_id, "ok": True, "ms": round((time.perf_counter() - started) * 1000, 1)}
            if isinstance(result, dict):
                reply["data"] = result
            send_json(reply)
        except Exception as exc:
            error = exc.as_dict() if hasattr(exc, "as_dict") else {"code": "internal_error", "message": str(exc)}
            send_json(
                {
                    "type": "ack",
                    "id": cmd_id,
                    "ok": False,
                    "ms": round((time.perf_counter() - started) * 1000, 1),
                    "error": error,
                }
            )

    def _push_frames(self, closed: threading.Event, send_ws, send_json):
        last_seq = 0
        last_gen = -1
        last_stream_id = None
        last_event_id = 0
        last_meta_sig = None
        last_heartbeat = 0.0
        while not closed.is_set() and not self._stop.is_set():
            snap = self.screen.live_snapshot(after_seq=last_seq, last_event_id=last_event_id)
            meta = snap["meta"]
            if meta.get("stream_id") != last_stream_id:
                last_stream_id = meta.get("stream_id")
                last_seq = 0
                last_event_id = 0
                snap = self.screen.live_snapshot(after_seq=0, last_event_id=0)
                meta = snap["meta"]
            jpeg = snap["jpeg"]
            last_gen = meta.pop("gen", last_gen)
            events = meta.get("events") or []
            if events:
                last_event_id = max(last_event_id, max(e["id"] for e in events))
            now = time.monotonic()
            sig = (
                meta.get("stream_id"),
                meta.get("paused"),
                meta.get("pause_reason"),
                meta.get("frame_available"),
                meta.get("busy"),
                meta.get("input_busy"),
                meta.get("device"),
                meta.get("viewport"),
            )
            if jpeg is not None:
                last_seq = meta["seq"]
                last_heartbeat = now
                last_meta_sig = sig
                header = json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                packet = struct.pack(">I", len(header)) + header + jpeg
                if not send_ws(0x2, packet):
                    return
                self.frames_pushed += 1
            elif sig != last_meta_sig or events or (now - last_heartbeat >= 0.8):
                last_meta_sig = sig
                last_heartbeat = now
                if not send_json({"type": "state", **meta}):
                    return
            self.screen.wait_update(last_seq=last_seq, last_gen=last_gen, timeout=0.25)
