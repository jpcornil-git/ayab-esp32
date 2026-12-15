#!/usr/bin/env python3
"""CLI utility to manage the LittleFS filesystem on an AYAB ESP32 target.

Supports listing and deleting files via WebSocket (/ws) and uploading and
downloading files via HTTP POST (/upload/*) and HTTP GET (/*), matching
components/services/srv_file.c and components/services/srv_websocket.c.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import os
import socket
import struct
import sys
import time
from typing import Any, Optional

DEFAULT_HOST = "ayab.local"
DEFAULT_PORT = 80
DEFAULT_TIMEOUT = 10.0

WS_PATH = "/ws"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# WebSocket message IDs from components/services/include/srv_websocket.h
JSON_MSG_REQ_LIST_FILES = 32
JSON_MSG_REP_LIST_FILES = 128 + JSON_MSG_REQ_LIST_FILES
JSON_MSG_REQ_DELETE_FILES = 33
JSON_MSG_REP_DELETE_FILES = 128 + JSON_MSG_REQ_DELETE_FILES

# Limits from components/services/srv_file.c
MAX_UPLOAD_SIZE = 200 * 1024  # 200 KB
CHUNK_SIZE = 8192

WS_OP_CONT = 0x0
WS_OP_TEXT = 0x1
WS_OP_BIN = 0x2
WS_OP_CLOSE = 0x8
WS_OP_PING = 0x9
WS_OP_PONG = 0xA


class LittleFSError(Exception):
    """Raised when a target operation fails."""


class WebSocketClient:
    """Minimal RFC 6455 WebSocket client using only the Python standard library."""

    def __init__(self, host: str, port: int, path: str, timeout: float = DEFAULT_TIMEOUT) -> None:
        self.host = host
        self.port = port
        self.path = path
        self.timeout = timeout
        self._sock: Optional[socket.socket] = None
        self._rx_buf = bytearray()

    def __enter__(self) -> "WebSocketClient":
        self.connect()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def connect(self) -> None:
        """Open TCP connection and complete the WebSocket HTTP upgrade handshake."""
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        self._sock = sock
        self._rx_buf.clear()

        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_for_hdr = f"[{self.host}]" if ":" in self.host and not self.host.startswith("[") else self.host
        host_header = host_for_hdr if self.port == 80 else f"{host_for_hdr}:{self.port}"
        request = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {host_header}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n"
            f"\r\n"
        ).encode("ascii")
        sock.sendall(request)

        while b"\r\n\r\n" not in self._rx_buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise LittleFSError("Connection closed during WebSocket handshake")
            self._rx_buf.extend(chunk)
            if len(self._rx_buf) > 16384:
                raise LittleFSError("WebSocket handshake response header too large")

        header_bytes, rest = bytes(self._rx_buf).split(b"\r\n\r\n", 1)
        self._rx_buf = bytearray(rest)

        lines = header_bytes.decode("latin-1").split("\r\n")
        status_parts = lines[0].split(" ", 2)
        if len(status_parts) < 2 or status_parts[1] != "101":
            raise LittleFSError(f"WebSocket handshake failed: {lines[0]}")

        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        expected_accept = base64.b64encode(
            hashlib.sha1((ws_key + WS_GUID).encode("ascii")).digest()
        ).decode("ascii")
        if headers.get("sec-websocket-accept") != expected_accept:
            raise LittleFSError("Invalid Sec-WebSocket-Accept header from server")

    def close(self) -> None:
        """Send a close frame (best effort) and close the underlying socket."""
        if self._sock is None:
            return
        try:
            self._send_frame(WS_OP_CLOSE, struct.pack("!H", 1000))
        except OSError:
            pass
        finally:
            try:
                self._sock.close()
            finally:
                self._sock = None

    def send_json(self, payload: dict[str, Any]) -> None:
        """Serialize a dictionary as JSON and send it as a WebSocket text frame."""
        data = json.dumps(payload).encode("utf-8")
        self._send_frame(WS_OP_TEXT, data)

    def recv_json_reply(self, expected_id: int) -> dict[str, Any]:
        """Wait for a JSON text frame matching expected_id, ignoring binary/other frames."""
        assert self._sock is not None
        deadline = time.monotonic() + self.timeout

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for WebSocket reply id={expected_id}")
            self._sock.settimeout(remaining)

            opcode, payload = self._recv_message()
            if opcode != WS_OP_TEXT:
                continue

            try:
                msg = json.loads(payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue

            if isinstance(msg, dict) and msg.get("id") == expected_id:
                return msg

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self._sock is None:
            raise LittleFSError("WebSocket is not connected")

        header = bytearray([0x80 | (opcode & 0x0F)])
        length = len(payload)
        mask_bit = 0x80

        if length < 126:
            header.append(mask_bit | length)
        elif length < 65536:
            header.append(mask_bit | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(mask_bit | 127)
            header.extend(struct.pack("!Q", length))

        mask_key = os.urandom(4)
        header.extend(mask_key)
        masked_payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + masked_payload)

    def _recv_exact(self, num_bytes: int) -> bytes:
        assert self._sock is not None
        while len(self._rx_buf) < num_bytes:
            chunk = self._sock.recv(max(4096, num_bytes - len(self._rx_buf)))
            if not chunk:
                raise LittleFSError("WebSocket connection closed unexpectedly")
            self._rx_buf.extend(chunk)
        data = bytes(self._rx_buf[:num_bytes])
        del self._rx_buf[:num_bytes]
        return data

    def _recv_frame(self) -> tuple[bool, int, bytes]:
        b1, b2 = self._recv_exact(2)
        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F

        if length == 126:
            (length,) = struct.unpack("!H", self._recv_exact(2))
        elif length == 127:
            (length,) = struct.unpack("!Q", self._recv_exact(8))

        mask_key = self._recv_exact(4) if masked else b""
        payload = self._recv_exact(length) if length else b""
        if masked:
            payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

        return fin, opcode, payload

    def _recv_message(self) -> tuple[int, bytes]:
        msg_opcode: Optional[int] = None
        fragments: list[bytes] = []

        while True:
            fin, opcode, payload = self._recv_frame()

            if opcode == WS_OP_PING:
                self._send_frame(WS_OP_PONG, payload)
                continue
            if opcode == WS_OP_PONG:
                continue
            if opcode == WS_OP_CLOSE:
                raise LittleFSError("WebSocket closed by target")

            if opcode != WS_OP_CONT:
                if msg_opcode is not None:
                    raise LittleFSError("Unexpected new WebSocket data frame before previous message finished")
                msg_opcode = opcode
            elif msg_opcode is None:
                raise LittleFSError("Unexpected WebSocket continuation frame")

            fragments.append(payload)
            if fin:
                return msg_opcode, b"".join(fragments)


def normalize_target_path(path: str, *, allow_trailing_slash: bool = False) -> str:
    """Validate and normalize a target LittleFS path to start with a single '/'."""
    if not path:
        raise LittleFSError("Target file path cannot be empty")
    if any(ch in path for ch in (" ", "?", "#")):
        raise LittleFSError(f"Target path cannot contain spaces, '?', or '#': {path!r}")

    normalized = "/" + path.lstrip("/")
    if not allow_trailing_slash and (normalized == "/" or normalized.endswith("/")):
        raise LittleFSError(f"Target path must specify a file, not a directory: {path!r}")
    return normalized


def ws_request(host: str, port: int, timeout: float, req_payload: dict[str, Any], rep_id: int) -> dict[str, Any]:
    """Send a JSON command over WebSocket and return the matching reply."""
    with WebSocketClient(host, port, WS_PATH, timeout=timeout) as ws:
        ws.send_json(req_payload)
        return ws.recv_json_reply(rep_id)


def list_files(host: str, port: int, timeout: float) -> list[dict[str, Any]]:
    """Return the list of files stored on the target LittleFS filesystem."""
    reply = ws_request(host, port, timeout, {"id": JSON_MSG_REQ_LIST_FILES}, JSON_MSG_REP_LIST_FILES)
    data = reply.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("list_files"), list):
        raise LittleFSError(f"Unexpected list_files reply format: {reply}")
    return data["list_files"]


def delete_files(host: str, port: int, timeout: float, target_paths: list[str]) -> list[str]:
    """Delete one or more files on the target LittleFS filesystem."""
    normalized = [normalize_target_path(p) for p in target_paths]
    reply = ws_request(
        host,
        port,
        timeout,
        {"id": JSON_MSG_REQ_DELETE_FILES, "list_files": normalized},
        JSON_MSG_REP_DELETE_FILES,
    )
    result = reply.get("result")
    if result != 0:
        raise LittleFSError(f"Delete failed on target (esp_err_t={result})")
    return normalized


def download_file(host: str, port: int, timeout: float, target_path: str, local_path: Optional[str]) -> tuple[str, int]:
    """Download a file from the target via HTTP GET and save it locally."""
    normalized = normalize_target_path(target_path)
    filename = os.path.basename(normalized)
    if not filename:
        raise LittleFSError(f"Cannot derive local filename from target path: {target_path!r}")

    if local_path is None:
        output_path = filename
    elif os.path.isdir(local_path) or local_path.endswith(("/", os.sep)):
        output_path = os.path.join(local_path, filename)
    else:
        output_path = local_path

    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", normalized)
        resp = conn.getresponse()
        if resp.status != 200:
            body = resp.read().decode("utf-8", errors="replace").strip()
            raise LittleFSError(f"HTTP {resp.status} {resp.reason}: {body or 'download failed'}")

        parent = os.path.dirname(output_path)
        if parent:
            os.makedirs(parent, exist_ok=True)

        total_bytes = 0
        with open(output_path, "wb") as fh:
            while True:
                chunk = resp.read(CHUNK_SIZE)
                if not chunk:
                    break
                fh.write(chunk)
                total_bytes += len(chunk)

        return output_path, total_bytes
    finally:
        conn.close()


def upload_file(host: str, port: int, timeout: float, local_path: str, target_path: str) -> tuple[str, int, str]:
    """Upload a local file to the target via HTTP POST /upload/*."""
    if not os.path.isfile(local_path):
        raise LittleFSError(f"Local file does not exist or is not a file: {local_path!r}")

    normalized = normalize_target_path(target_path, allow_trailing_slash=True)
    if normalized.endswith("/"):
        normalized += os.path.basename(os.path.abspath(local_path))

    file_size = os.path.getsize(local_path)
    if file_size > MAX_UPLOAD_SIZE:
        raise LittleFSError(
            f"File size ({file_size} bytes) exceeds target limit of {MAX_UPLOAD_SIZE} bytes (200 KB)"
        )

    with open(local_path, "rb") as fh:
        data = fh.read()

    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request(
            "POST",
            f"/upload{normalized}",
            body=data,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Length": str(len(data)),
            },
        )
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", errors="replace").strip()
        if resp.status != 200:
            raise LittleFSError(f"HTTP {resp.status} {resp.reason}: {body or 'upload failed'}")
        return normalized, len(data), body
    finally:
        conn.close()


def print_file_list(entries: list[dict[str, Any]], as_json: bool) -> None:
    """Print the LittleFS file list either as JSON or as a formatted table."""
    if as_json:
        print(json.dumps(entries, indent=2))
        return

    if not entries:
        print("No files found.")
        return

    sorted_entries = sorted(entries, key=lambda item: str(item.get("name", "")))
    name_width = max(len("Name"), *(len(str(item.get("name", ""))) for item in sorted_entries))
    size_width = max(len("Size"), *(len(str(item.get("size", 0))) for item in sorted_entries))
    has_url = any("url" in item for item in sorted_entries)

    header = f"{'Name':<{name_width}}  {'Size':>{size_width}}"
    if has_url:
        header += "  URL"
    print(header)
    print("-" * len(header))

    total_size = 0
    for item in sorted_entries:
        name = str(item.get("name", ""))
        size = int(item.get("size", 0))
        total_size += size
        line = f"{name:<{name_width}}  {size:>{size_width}}"
        if has_url and "url" in item:
            line += f"  {item['url']}"
        print(line)

    print(f"\n{len(sorted_entries)} file(s), {total_size} bytes total")


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    common_parser = argparse.ArgumentParser(add_help=False)
    common_parser.add_argument(
        "-H",
        "--host",
        default=argparse.SUPPRESS,
        help=f"Target hostname or IP address (default: {DEFAULT_HOST})",
    )
    common_parser.add_argument(
        "-p",
        "--port",
        type=int,
        default=argparse.SUPPRESS,
        help=f"Target HTTP/WebSocket port (default: {DEFAULT_PORT})",
    )
    common_parser.add_argument(
        "-t",
        "--timeout",
        type=float,
        default=argparse.SUPPRESS,
        help=f"Network timeout in seconds (default: {DEFAULT_TIMEOUT})",
    )

    parser = argparse.ArgumentParser(
        prog="esp32_littlefs",
        description="Manage files on the ESP32 LittleFS filesystem via WebSocket and HTTP.",
        parents=[common_parser],
    )
    parser.set_defaults(host=DEFAULT_HOST, port=DEFAULT_PORT, timeout=DEFAULT_TIMEOUT)

    subparsers = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    list_parser = subparsers.add_parser(
        "list",
        aliases=["ls"],
        parents=[common_parser],
        help="List all files on the target LittleFS filesystem",
    )
    list_parser.add_argument("--json", action="store_true", help="Output file list as JSON")

    download_parser = subparsers.add_parser(
        "download",
        parents=[common_parser],
        help="Download a file from the target",
    )
    download_parser.add_argument("targetFilePath", help="Path of the file on the target (e.g. /www/index.html)")
    download_parser.add_argument("localFile", nargs="?", help="Optional local destination path")

    upload_parser = subparsers.add_parser(
        "upload",
        parents=[common_parser],
        help="Upload a local file to the target",
    )
    upload_parser.add_argument("localFile", help="Path to the local file to upload")
    upload_parser.add_argument("targetFilePath", help="Destination path on the target (e.g. /www/index.html)")

    delete_parser = subparsers.add_parser(
        "delete",
        aliases=["rm"],
        parents=[common_parser],
        help="Delete one or more files on the target",
    )
    delete_parser.add_argument("targetFilePath", nargs="+", help="Path(s) of file(s) to delete on the target")

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    """Entry point for the esp32_littlefs CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command in ("list", "ls"):
            entries = list_files(args.host, args.port, args.timeout)
            print_file_list(entries, args.json)
        elif args.command == "download":
            output_path, size = download_file(args.host, args.port, args.timeout, args.targetFilePath, args.localFile)
            print(f"Downloaded {args.targetFilePath} -> {output_path} ({size} bytes)")
        elif args.command == "upload":
            dest_path, size, msg = upload_file(args.host, args.port, args.timeout, args.localFile, args.targetFilePath)
            print(f"Uploaded {args.localFile} -> {dest_path} ({size} bytes): {msg}")
        elif args.command in ("delete", "rm"):
            deleted = delete_files(args.host, args.port, args.timeout, args.targetFilePath)
            print(f"Deleted: {', '.join(deleted)}")
    except (LittleFSError, OSError, TimeoutError, http.client.HTTPException) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
