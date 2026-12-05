"""Human-in-the-loop network approval gate and local HTTP/HTTPS proxy.

Every outbound HTTP/HTTPS request—whether via the `http_request` tool or via
subprocesses configured with `HTTP_PROXY`/`HTTPS_PROXY`—requires explicit user
approval. Denied requests return an HTTP 404 Not Found response to the agent.
"""

from __future__ import annotations

import select
import socket
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

MAX_RESPONSE_CHARS = 20_000


@dataclass
class NetworkDecision:
    """Record of a single network approval decision."""

    timestamp: str
    method: str
    target: str
    allowed: bool


def _default_prompt(method: str, target: str) -> bool:
    """Prompt the operator on stdin for network access approval."""
    try:
        answer = input(f"\n[HOMIE NET GATE] Allow {method} -> {target}? [y/N]: ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


class NetworkGate:
    """Coordinates interactive approval for all outbound network requests."""

    def __init__(
        self,
        approval_callback: Callable[[str, str], bool] | None = None,
    ) -> None:
        self._callback = approval_callback or _default_prompt
        self._lock = threading.Lock()
        self.decisions: list[NetworkDecision] = []

    def ask_approval(self, method: str, target: str) -> bool:
        """Ask the operator whether to allow `method` to `target`."""
        with self._lock:
            allowed = bool(self._callback(method.upper(), target))
            self.decisions.append(
                NetworkDecision(
                    timestamp=datetime.now(timezone.utc).isoformat(),
                    method=method.upper(),
                    target=target,
                    allowed=allowed,
                )
            )
            return allowed

    def http_request(
        self,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: str | None = None,
        timeout: int = 15,
    ) -> dict[str, Any]:
        """Perform a gated HTTP(S) request; returns 404 when denied."""
        method_upper = method.upper()
        if not self.ask_approval(method_upper, url):
            return {
                "ok": False,
                "status": 404,
                "error": "404 Not Found",
                "body": "404 Not Found",
            }

        data = body.encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            url=url,
            data=data,
            headers=headers or {},
            method=method_upper,
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(MAX_RESPONSE_CHARS + 1)
                text = raw[:MAX_RESPONSE_CHARS].decode("utf-8", errors="replace")
                return {
                    "ok": True,
                    "status": resp.status,
                    "headers": dict(resp.headers),
                    "body": text,
                    "truncated": len(raw) > MAX_RESPONSE_CHARS,
                }
        except urllib.error.HTTPError as exc:
            err_body = exc.read(MAX_RESPONSE_CHARS).decode("utf-8", errors="replace")
            return {
                "ok": False,
                "status": exc.code,
                "error": str(exc),
                "body": err_body,
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "ok": False,
                "status": 0,
                "error": str(exc),
                "body": "",
            }


def _make_proxy_handler(gate: NetworkGate) -> type[BaseHTTPRequestHandler]:
    """Create a proxy request handler bound to a specific NetworkGate."""

    class _ProxyHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Silence default stderr access logs to keep agent console clean.
            return

        def _send_404(self) -> None:
            payload = b"404 Not Found\n"
            self.send_response(404, "Not Found")
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(payload)

        def do_CONNECT(self) -> None:  # noqa: N802
            target = self.path
            if not gate.ask_approval("CONNECT", target):
                self._send_404()
                return

            host, _, port_str = target.partition(":")
            port = int(port_str) if port_str else 443
            try:
                upstream = socket.create_connection((host, port), timeout=15)
            except OSError:
                self._send_404()
                return

            self.send_response(200, "Connection Established")
            self.end_headers()

            client_sock = self.connection
            sockets = [client_sock, upstream]
            try:
                while True:
                    readable, _, exceptional = select.select(sockets, [], sockets, 30.0)
                    if exceptional or not readable:
                        break
                    for sock in readable:
                        data = sock.recv(65536)
                        if not data:
                            return
                        dest = upstream if sock is client_sock else client_sock
                        dest.sendall(data)
            except OSError:
                pass
            finally:
                upstream.close()

        def _handle_http(self) -> None:
            target = self.path
            if not gate.ask_approval(self.command, target):
                self._send_404()
                return

            content_len = int(self.headers.get("Content-Length", "0") or "0")
            body = self.rfile.read(content_len) if content_len > 0 else None
            fwd_headers = {
                k: v
                for k, v in self.headers.items()
                if k.lower() not in {"host", "proxy-connection", "connection"}
            }
            req = urllib.request.Request(
                url=target,
                data=body,
                headers=fwd_headers,
                method=self.command,
            )
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    resp_body = resp.read()
                    self.send_response(resp.status)
                    for k, v in resp.headers.items():
                        if k.lower() not in {"transfer-encoding", "connection"}:
                            self.send_header(k, v)
                    self.send_header("Content-Length", str(len(resp_body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(resp_body)
            except urllib.error.HTTPError as exc:
                err_body = exc.read()
                self.send_response(exc.code)
                self.send_header("Content-Length", str(len(err_body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(err_body)
            except Exception:  # noqa: BLE001
                self._send_404()

        do_GET = _handle_http  # noqa: N815
        do_POST = _handle_http  # noqa: N815
        do_PUT = _handle_http  # noqa: N815
        do_DELETE = _handle_http  # noqa: N815
        do_HEAD = _handle_http  # noqa: N815
        do_OPTIONS = _handle_http  # noqa: N815
        do_PATCH = _handle_http  # noqa: N815

    return _ProxyHandler


class ApprovalProxyServer:
    """Context-managed local HTTP/HTTPS proxy backed by a NetworkGate."""

    def __init__(self, gate: NetworkGate, host: str = "127.0.0.1", port: int = 0) -> None:
        self.gate = gate
        self.host = host
        self.port = port
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def proxy_url(self) -> str:
        if self._server is None:
            raise RuntimeError("Proxy server is not running")
        actual_port = self._server.server_address[1]
        return f"http://{self.host}:{actual_port}"

    def start(self) -> str:
        """Start the background proxy thread and return its URL."""
        if self._server is not None:
            return self.proxy_url
        handler = _make_proxy_handler(self.gate)
        self._server = ThreadingHTTPServer((self.host, self.port), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.proxy_url

    def stop(self) -> None:
        """Shut down the background proxy server."""
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def __enter__(self) -> "ApprovalProxyServer":
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()
