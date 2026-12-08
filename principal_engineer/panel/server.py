"""Zero-dependency local HTTP/JSON server bridging the custom Web UI to PanelController."""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from principal_engineer.panel.controller import (
    FEATURE_LIST,
    KNOWN_PROVIDERS,
    STRICTNESS_OPTIONS,
    PanelController,
)

WEB_DIR = Path(__file__).resolve().parent / "web"

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
}

_STATIC_FILES = ("/styles.css", "/app.js", "/logo.png", "/favicon.ico")
_ICON_RE = re.compile(r"/icon-(16|32|48|64|128|256)\.png")


class PanelHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer holding controller, session token, and lifecycle state."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        controller: PanelController,
        *,
        scope: str | None = None,
        web_dir: Path = WEB_DIR,
    ) -> None:
        self.controller = controller
        self.scope_override = scope
        self.web_dir = web_dir
        self.token = secrets.token_urlsafe(24)
        self.shutdown_event = threading.Event()
        self.client_connected = threading.Event()
        self.last_heartbeat = time.monotonic()
        super().__init__(server_address, PanelRequestHandler)

    @property
    def url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}/"


class PanelRequestHandler(BaseHTTPRequestHandler):
    """Request handler for static UI assets and local JSON API endpoints."""

    server: PanelHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Suppress noisy stderr request logs during normal desktop operation.
        return

    def _send_bytes(
        self,
        payload: bytes,
        content_type: str,
        status: int = HTTPStatus.OK,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_bytes(raw, "application/json; charset=utf-8", status=status)

    def _read_json_body(self) -> dict[str, Any]:
        length_raw = self.headers.get("Content-Length", "0")
        try:
            length = int(length_raw)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header.") from exc
        if length <= 0:
            return {}
        if length > 2 * 1024 * 1024:
            raise ValueError("Request body exceeds 2 MiB limit.")
        raw = self.rfile.read(length)
        if not raw.strip():
            return {}
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("JSON body must be an object.")
        return parsed

    def _require_token(self, query_params: dict[str, list[str]] | None = None) -> bool:
        provided = self.headers.get("X-Panel-Token", "")
        if not provided and query_params:
            token_vals = query_params.get("token")
            if token_vals:
                provided = token_vals[0]
        if not provided or not secrets.compare_digest(provided, self.server.token):
            self._send_json({"error": "Invalid or missing panel session token."}, HTTPStatus.FORBIDDEN)
            return False
        return True

    def _host_ok(self) -> bool:
        """Reject requests whose Host header is not this server (blocks DNS rebinding)."""
        port = self.server.server_address[1]
        host = (self.headers.get("Host") or "").strip().lower()
        if host in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self._send_json({"error": "Unexpected Host header."}, HTTPStatus.FORBIDDEN)
        return False

    def _touch_client(self) -> None:
        self.server.last_heartbeat = time.monotonic()
        self.server.client_connected.set()

    def _serve_static(self, rel_path: str) -> None:
        target = (self.server.web_dir / rel_path).resolve()
        try:
            target.relative_to(self.server.web_dir.resolve())
        except ValueError:
            self._send_json({"error": "Forbidden path."}, HTTPStatus.FORBIDDEN)
            return
        if not target.is_file():
            self._send_json({"error": f"Asset not found: {rel_path}"}, HTTPStatus.NOT_FOUND)
            return
        ctype = _CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        data = target.read_bytes()
        if rel_path == "index.html":
            text = data.decode("utf-8").replace("__PANEL_TOKEN__", self.server.token)
            data = text.encode("utf-8")
            self._touch_client()
        self._send_bytes(data, ctype, HTTPStatus.OK)

    def _maybe_save_payload(self, body: dict[str, Any]) -> None:
        if "agents_matrix" not in body:
            return
        self.server.controller.save_config(
            agents_matrix=body["agents_matrix"],
            feasibility_strictness=str(body.get("feasibility_strictness", "usually")),
            research_cfg=body.get("research_cfg"),
            verify_patterns_block=body.get("verify_patterns_block"),
            scope=body.get("scope", self.server.scope_override),
        )

    def do_GET(self) -> None:  # noqa: N802
        if not self._host_ok():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        params = parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            self._serve_static("index.html")
            return
        if path in _STATIC_FILES or _ICON_RE.fullmatch(path):
            self._serve_static(path.lstrip("/"))
            return

        if path.startswith("/api/") and not self._require_token(params):
            return

        if path == "/api/state":
            try:
                self._touch_client()
                state = self.server.controller.get_state()
                state["meta"] = {
                    "features": list(FEATURE_LIST),
                    "strictness_options": list(STRICTNESS_OPTIONS),
                    "known_providers": list(KNOWN_PROVIDERS),
                    "scope_override": self.server.scope_override,
                }
                self._send_json(state)
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/memory":
            try:
                self._touch_client()
                query = (params.get("query") or [""])[0].strip()
                category_raw = (params.get("category") or [""])[0].strip()
                category = None if (not category_raw or category_raw == "all") else category_raw
                project_raw = (params.get("project") or [""])[0].strip()
                project = project_raw or None
                limit_raw = (params.get("limit") or ["25"])[0]
                limit = max(1, min(100, int(limit_raw))) if limit_raw.isdigit() else 25
                items = self.server.controller.search_memory(
                    query=query,
                    project=project,
                    category=category,
                    limit=limit,
                )
                self._send_json({"items": items})
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        self._send_json({"error": f"Unknown endpoint: {path}"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        if not self._host_ok():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        params = parse_qs(parsed.query)

        if not self._require_token(params):
            return

        if path == "/api/heartbeat":
            self._touch_client()
            self._send_json({"ok": True})
            return

        if path == "/api/shutdown":
            self.server.shutdown_event.set()
            self._send_json({"ok": True})
            return

        try:
            body = self._read_json_body()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        self._touch_client()
        ctrl = self.server.controller
        scope = body.get("scope", self.server.scope_override)

        try:
            if path == "/api/config":
                saved = ctrl.save_config(
                    agents_matrix=body.get("agents_matrix") or {},
                    feasibility_strictness=str(body.get("feasibility_strictness", "usually")),
                    research_cfg=body.get("research_cfg"),
                    verify_patterns_block=body.get("verify_patterns_block"),
                    scope=scope,
                )
                self._send_json({"ok": True, "config": saved})
                return

            if path == "/api/preview":
                self._maybe_save_payload(body)
                preview = ctrl.preview_apply(scope=scope)
                self._send_json({"ok": True, "preview": preview})
                return

            if path == "/api/apply":
                self._maybe_save_payload(body)
                applied = ctrl.apply_changes(scope=scope)
                self._send_json({"ok": True, "applied": applied, "state": ctrl.get_state()})
                return

            if path == "/api/search-key":
                provider = str(body.get("provider") or "").strip().lower()
                api_key = str(body.get("api_key") or "")
                ctrl.save_search_key(provider, api_key)
                self._send_json({"ok": True, "key_presence": ctrl.get_state()["key_presence"]})
                return

            if path == "/api/memory/promote":
                title = str(body.get("title") or "").strip()
                snippet = str(body.get("snippet") or "").strip()
                project = str(body.get("project") or "_global").strip() or "_global"
                lines = ctrl.promote_to_core(title, snippet, project=project)
                self._send_json({"ok": True, "lines": lines})
                return

            self._send_json({"error": f"Unknown endpoint: {path}"}, HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._host_ok():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        params = parse_qs(parsed.query)

        if not self._require_token(params):
            return

        if path.startswith("/api/memory/"):
            item_id = unquote(path[len("/api/memory/") :]).strip()
            if not item_id:
                self._send_json({"error": "Missing memory item id."}, HTTPStatus.BAD_REQUEST)
                return
            try:
                self._touch_client()
                deleted = self.server.controller.delete_memory(item_id)
                self._send_json({"ok": True, "deleted": deleted})
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        self._send_json({"error": f"Unknown endpoint: {path}"}, HTTPStatus.NOT_FOUND)


def create_panel_server(
    controller: PanelController,
    *,
    scope: str | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    web_dir: Path = WEB_DIR,
) -> PanelHTTPServer:
    """Create a local-only panel server bound to 127.0.0.1."""
    return PanelHTTPServer((host, port), controller, scope=scope, web_dir=web_dir)
