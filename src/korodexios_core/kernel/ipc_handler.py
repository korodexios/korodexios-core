"""The HTTP handler of the control plane: routing, the token check, the replies."""

from __future__ import annotations

import contextlib
import errno
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable, Mapping, Sequence
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from .caller_check import throttled
from .http_errors import PlainErrors
from .http_files import (
    IpcFile,
    copy_file,
    mount_headers,
    page_headers,
    plan_file,
)
from .http_guard import CorsAnswer, HeaderDeadline
from .ipc_client import _decode
from .ipc_wire import (
    ACTING_ROUTES,
    CONTENT_JSON,
    CONTENT_PLAIN,
    HEALTH_PATH,
    JOBS_PATH,
    MAX_IPC_PAYLOAD_BYTES,
    MAX_STREAMS,
    PAYLOAD_TOO_LARGE,
    RELOAD_PATH,
    REQUEST_TIMEOUT_SECONDS,
    ROUTES,
    RPC_PATH,
    SCHEMA_PATH,
    SHUTDOWN_PATH,
    STATIC_METHODS,
    STATUS_PATH,
    TOKEN_HEADER,
    WHOAMI_PATH,
    IpcRequest,
    IpcResponse,
    IpcRoute,
    IpcStaticMount,
    IpcStream,
    normalize_route_path,
)
from .request_tracker import TrackedHTTPServer
from .ui_session import credentials, renewal_header, with_renewal
from .users import (
    Caller,
    acting_as,
    from_control_plane,
    label_agent,
)
from .websocket import IpcWebSocket, WebSocket, accept_key, offered_protocols

if TYPE_CHECKING:
    from .ipc import IpcServer


def _index_file(mount: IpcStaticMount, directory: Path) -> Path | None:
    """Return the first index file *mount* accepts inside *directory*, or None."""
    for name in mount.index_names:
        candidate = directory / str(name)
        if candidate.is_file():
            return candidate
    return None


class _ControlServer(TrackedHTTPServer):
    """ThreadingHTTPServer that knows which chassis control plane it serves."""

    kdx_ipc: IpcServer


_TEARDOWN_ERRNOS = frozenset({errno.EBADF, errno.EPIPE, errno.ECONNRESET, errno.ECONNABORTED})


def _is_teardown_error(exc: BaseException) -> bool:
    """Return True when *exc* is a socket that closed underneath a live handler.

    Stopping the control plane closes the listening socket while a worker thread is still
    answering a client: the peer goes away, the descriptor goes away, and the handler is
    left holding a write nobody will read. That is an ending, not a fault.
    """
    ended = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError)
    if isinstance(exc, ended):
        return True
    return isinstance(exc, OSError) and int(getattr(exc, "errno", 0) or 0) in _TEARDOWN_ERRNOS


class _ControlHandler(PlainErrors, HeaderDeadline, CorsAnswer, BaseHTTPRequestHandler):
    """Routes the chassis control plane, the module routes, and the token check."""

    protocol_version = "HTTP/1.1"
    server_version = "korodexios"
    timeout = REQUEST_TIMEOUT_SECONDS

    def handle(self) -> None:
        """Serve the connection; a failed TLS handshake ends it without a traceback.

        Over https the handshake runs on the first read, inside this thread, so a plain
        http probe or a client that does not trust the certificate surfaces here as an
        SSLError. That is the client's mistake, not the daemon's, and it is noted at
        debug level instead of being printed to the daemon's stderr.
        """
        try:
            super().handle()
        except ssl.SSLError as exc:
            self.close_connection = True
            ipc = getattr(self.server, "kdx_ipc", None)
            logger = getattr(ipc, "logger", None)
            if logger is not None:
                logger.debug("ipc tls handshake refused", error=str(exc))

    def do_HEAD(self) -> None:
        """Answer a header-only read; static assets and caches rely on it."""
        self._dispatch("HEAD")

    def do_GET(self) -> None:
        """Serve /health, /api/v1/schema, /api/v1/status, and module GET routes."""
        self._dispatch("GET")

    def do_POST(self) -> None:
        """Serve /api/v1/shutdown, /api/v1/reload, /api/v1/rpc, and module POST routes."""
        self._dispatch("POST")

    def do_PUT(self) -> None:
        """Serve module routes that accept PUT."""
        self._dispatch("PUT")

    def do_PATCH(self) -> None:
        """Serve module routes that accept PATCH."""
        self._dispatch("PATCH")

    def do_DELETE(self) -> None:
        """Serve module routes that accept DELETE."""
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        """Answer one request, and swallow only a socket that closed while answering it.

        The chassis stops while a client may still be mid-request. A pipe or descriptor
        that vanished is recorded and ends this connection; any other error is left to
        rise, because a handler that hides a real fault answers nothing at all.
        """
        try:
            self._route(method)
        except OSError as exc:
            if not _is_teardown_error(exc):
                raise
            self.close_connection = True
            self._note_socket_gone(exc, f"{method} dispatch")

    def _route(self, method: str) -> None:
        ipc = cast("_ControlServer", self.server).kdx_ipc
        ipc.count_request()
        refusal = ipc.cross_origin_refusal(self.headers.get("Host"), self.headers.get("Origin"))
        if refusal is not None:
            hint = (
                "call the control plane from the CLI, curl, or a page the daemon serves "
                "itself; list a separate web app's origin in core.ipc.cors_origins"
            )
            self._reply(403, {"error": refusal, "hint": hint})
            return
        self._cors = ipc.cors_origin(self.headers.get("Origin"))
        if method == "OPTIONS":
            self._send(204 if self._cors else 403, b"", "text/plain")
            return
        # a listed foreign origin presents its token in a header; the cookie stays home
        token, session = credentials(self.headers, ipc.cookie_auth and not self._cors)
        if wait := throttled(ipc, self._address()):
            self._reply(429, {"error": "too many wrong tokens", "retry_after": wait})
            return
        caller = label_agent(ipc.identify(token, session, self._address()), self.headers)
        self._renewal = renewal_header(ipc, session, self.headers) if caller and session else ()
        with acting_as(caller), from_control_plane():
            self._route_as(ipc, method, caller)

    def _refuse(
        self,
        ipc: IpcServer,
        path: str,
        caller: Caller | None,
        required: str,
        *,
        acting: bool = False,
    ) -> None:
        """Answer 401 (who are you?) or 403 (not allowed), and audit an attempt to act."""
        acting = acting or path in ACTING_ROUTES
        if caller is None:
            if acting:
                ipc.audit_event(path, None, "unauthenticated", address=self._address())
            self._reply(
                401,
                {
                    "error": f"{TOKEN_HEADER} header missing or invalid for {path}",
                    "hint": "present core.ipc.token or a user token from 'kdx users add'; "
                    "core.ipc.auth: false opens status reads only",
                },
            )
            return
        if acting:
            # A known caller may say what they tried to run; an unknown one is not read.
            command = ""
            if path == RPC_PATH:
                payload = self._read_payload()
                if isinstance(payload, Mapping):
                    command = str(payload.get("command") or "")
            ipc.audit_event(
                path,
                caller,
                f"denied: needs {required}",
                command=command,
                address=self._address(),
            )
        self._reply(
            403,
            {
                "error": f"{path} needs the {required} role; {caller.name} is {caller.role}",
                "hint": "an admin can change it with 'kdx users role NAME ROLE'",
            },
        )

    def _address(self) -> str:
        return str(self.client_address[0]) if self.client_address else ""

    def _route_as(self, ipc: IpcServer, method: str, caller: Caller | None) -> None:
        path = normalize_route_path(self.path)
        module_route = ipc.lookup_route(path)
        if path not in ROUTES and module_route is None:
            mounted = ipc.lookup_static(path)
            if mounted is not None:
                self._serve_static(ipc, mounted[0], mounted[1], method, caller)
                return
            self._reply(404, {"error": f"no such endpoint: {path}"})
            return
        if module_route is not None:
            self._serve_module_route(ipc, module_route, method, caller)
            return
        required = ipc.required_role(path)
        if required is not None and (caller is None or not caller.allows(required)):
            self._refuse(ipc, path, caller, required)
            return
        if path == WHOAMI_PATH:
            self._reply(200, ipc.whoami(caller))
            return
        if path == HEALTH_PATH:
            self._reply(200, ipc.health())
            return
        if path == SCHEMA_PATH:
            if method != "GET":
                self._reply(405, {"error": "schema expects GET"})
                return
            self._reply(200, ipc.api_contract())
            return
        if path == STATUS_PATH:
            if method != "GET":
                self._reply(405, {"error": "status expects GET"})
                return
            self._reply(200, ipc.status_snapshot())
            return
        if path == RELOAD_PATH:
            if method != "POST":
                self._reply(405, {"error": "reload expects POST"})
                return
            answer = ipc.request_reload()
            ipc.audit_event(
                RELOAD_PATH,
                caller,
                "refused" if "error" in answer else "ok",
                detail=answer.get("changed"),
                address=self._address(),
            )
            self._reply(422 if "error" in answer else 200, answer)  # 422: old config still runs
            return
        if path == RPC_PATH:
            if method != "POST":
                self._reply(405, {"error": "rpc expects POST"})
                return
            payload = self._read_payload()
            if payload is PAYLOAD_TOO_LARGE:
                self._reply(PAYLOAD_TOO_LARGE, {"error": "request body too large"})
                return
            status, answer = ipc.handle_rpc(payload)
            command = str(payload.get("command") or "") if isinstance(payload, Mapping) else ""
            if status == 202:
                outcome = f"started {answer['job']['id']}"
                command = str(answer["job"].get("command") or command)
            elif status == 200:
                command = str(answer["result"].get("path") or command)
                outcome = f"exit {answer['result'].get('exit_code')}"
            else:
                outcome = f"refused {status}: {answer.get('error', '')}"
            action = "job" if isinstance(payload, Mapping) and payload.get("background") else "rpc"
            args = payload.get("args") if isinstance(payload, Mapping) else None
            ipc.audit_event(
                action, caller, outcome, command=command, detail=args, address=self._address()
            )
            self._reply(status, answer)
            return
        if path == JOBS_PATH:
            if method == "POST":
                if caller is not None and not caller.allows("operator"):
                    self._refuse(ipc, path, caller, "operator", acting=True)
                    return
                payload = self._read_payload()
                if payload is PAYLOAD_TOO_LARGE:
                    self._reply(PAYLOAD_TOO_LARGE, {"error": "request body too large"})
                    return
                job_id = payload.get("cancel") if isinstance(payload, Mapping) else None
                if not job_id:
                    self._reply(400, {"error": 'POST /api/v1/jobs expects {"cancel": "job-N"}'})
                    return
                self._reply(*ipc.handle_cancel(str(job_id)))
                return
            if method != "GET":
                self._reply(405, {"error": 'jobs expects GET, or POST {"cancel": id}'})
                return
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._reply(*ipc.handle_jobs(str(query.get("id", [""])[0])))
            return
        if method != "POST":
            self._reply(405, {"error": "shutdown expects POST"})
            return
        # Ask the chassis to stop before committing the response: 'accepted: true'
        # is the contract that the shutdown was requested, so a client that sees it
        # must be able to rely on it having happened. Replying first raced the call
        # on slow runners, where the response landed before the counter moved.
        ipc.audit_event(SHUTDOWN_PATH, caller, "ok", address=self._address())
        ipc.request_shutdown()
        self._reply(200, {"accepted": True, "state": ipc.health()["state"]})

    def _serve_module_route(
        self, ipc: IpcServer, route: IpcRoute, method: str, caller: Caller | None = None
    ) -> None:
        """Answer one module-declared route, mapping the handler result to HTTP."""
        if not route.allows(method):
            self._reply(
                405,
                {"error": f"{route.path} accepts {', '.join(route.methods)}", "method": method},
            )
            return
        if route.auth:
            # A read needs a viewer; a write needs an operator unless the route names a role.
            required = route.role or ("viewer" if method in ("GET", "HEAD") else "operator")
            if caller is None or not caller.allows(required):
                # A refused write, or a call to a named-role route, is an attempt to act.
                self._refuse(
                    ipc,
                    route.path,
                    caller,
                    required,
                    acting=bool(route.role) or method not in ("GET", "HEAD"),
                )
                return
        body = self._read_payload()
        if body is PAYLOAD_TOO_LARGE:
            self._reply(PAYLOAD_TOO_LARGE, {"error": "request body too large", "route": route.path})
            return
        request = IpcRequest(
            method=method,
            path=route.path,
            query=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query),
            payload=body,
            headers=dict(self.headers.items()),
            caller=caller,
        )
        try:
            result = route.handler(request)
        except Exception as exc:
            ipc.count_error()
            if ipc.logger is not None:
                ipc.logger.error(
                    f"route {route.path} failed: {type(exc).__name__}: {exc}",
                    module=route.module,
                )
            # An anonymous caller (an 'auth=False' route) learns that it failed, not why:
            # exception text can carry paths, hosts, and query fragments.
            detail = (
                f"{type(exc).__name__}: {exc}"
                if caller is not None
                else (f"{type(exc).__name__}; the daemon log has the details")
            )
            self._reply(500, {"error": detail, "route": route.path, "module": route.module})
            return
        status: int = 200
        payload: Any = result
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], int):
            status, payload = cast("tuple[int, Any]", result)
        self._reply_value(status, payload, route)

    def _reply_value(self, status: int, payload: Any, route: IpcRoute) -> None:
        """Answer with whatever the handler returned, keeping its meaning intact.

        An IpcResponse owns its media type, bytes keep theirs, and anything else
        is rendered as JSON exactly as it always was - so a module that never
        heard of content types still gets the v1 behaviour for free.
        """
        if isinstance(payload, IpcStream):
            self._stream(payload)
            return
        if isinstance(payload, IpcWebSocket):
            self._websocket(payload)
            return
        if isinstance(payload, IpcFile):
            self._send_file(cast("_ControlServer", self.server).kdx_ipc, payload, self.command)
            return
        if isinstance(payload, IpcResponse):
            # The response owns its status and media type; the route only decided
            # the path, so 'IpcResponse.text(..., status=201)' means 201.
            self._send(payload.status, payload.body, payload.content_type, payload.headers)
            return
        if isinstance(payload, bytearray | memoryview | bytes):
            self._send(status, bytes(payload), route.binary_content_type())
            return
        if isinstance(payload, str) and route.declared_content_type() != CONTENT_JSON:
            self._send(status, payload.encode("utf-8"), route.declared_content_type())
            return
        self._reply(status, payload)

    def _serve_static(
        self,
        ipc: IpcServer,
        mount: IpcStaticMount,
        subpath: str,
        method: str,
        caller: Caller | None = None,
    ) -> None:
        """Serve one file from a mounted static directory, with its own media type."""
        if not mount.allows(method):
            message = f"{mount.prefix} serves {', '.join(STATIC_METHODS)}"
            self._reply(405, {"error": message, "method": method})
            return
        if mount.auth and (caller is None or not caller.allows("viewer")):
            self._refuse(ipc, mount.prefix, caller, "viewer")
            return
        target = mount.resolve(subpath)
        if target is None:
            message = f"{subpath!r} cannot read outside the mounted directory"
            self._reply(403, {"error": message, "prefix": mount.prefix})
            return
        if target.is_dir():
            target = _index_file(mount, target)
        if target is None or not target.is_file():
            self._reply(404, {"error": f"no such file below {mount.prefix}", "path": f"/{subpath}"})
            return
        if not subpath.strip("/") and not str(self.path).split("?", 1)[0].endswith("/"):
            # '/ui' is the directory itself; without the slash a browser resolves the
            # page's relative assets against '/', so the client is sent to '/ui/'.
            query = f"?{self.path.split('?', 1)[1]}" if "?" in str(self.path) else ""
            location = (("Location", f"{mount.prefix}/{query}"),)
            self._send(301, b"", CONTENT_PLAIN, location, body=False)
            return
        self._send_static_file(ipc, mount, target, method)

    def _send_static_file(
        self, ipc: IpcServer, mount: IpcStaticMount, target: Path, method: str
    ) -> None:
        """Answer with *target* from a mount: conditional, whole or one range, in chunks."""
        headers = mount_headers(target, embeddable=mount.embeddable, untrusted=mount.untrusted)
        self._send_file(ipc, IpcFile(target, "", mount.cache_control, headers), method)

    def _send_file(self, ipc: IpcServer, answer: IpcFile, method: str) -> None:
        """Answer with a file: 304, 200, 206 or 416, read CHUNK_BYTES at a time."""
        try:
            plan = plan_file(answer, self.headers.get("Range"), self.headers.get("If-None-Match"))
        except OSError as exc:
            ipc.count_error()
            self._reply(500, {"error": f"cannot read {Path(answer.path).name}: {exc}"})
            return
        length = () if plan.status == 304 else (("Content-Length", str(plan.length)),)
        self._send(plan.status, b"", plan.content_type, (*plan.headers, *length), body=False)
        if str(method).upper() == "HEAD" or not plan.length:
            return
        try:
            copy_file(plan, self.wfile.write)
        except OSError as exc:
            if not _is_teardown_error(exc):
                ipc.count_error()  # the headers are out: the client sees a short body
            self._note_socket_gone(exc, "file body")

    def _stream(self, stream: IpcStream) -> None:
        """Write a feed chunk by chunk; a vanished client ends it quietly.

        Every open feed holds a server thread for as long as the client stays, so the
        number of feeds is bounded (MAX_STREAMS); one over the bound is answered 503.
        """
        ipc = cast("_ControlServer", self.server).kdx_ipc
        if not ipc.open_stream():
            close = getattr(stream.chunks, "close", None)
            if callable(close):
                close()
            self._reply(503, {"error": "too many open streams", "limit": MAX_STREAMS})
            return
        try:
            self._write_stream(stream)
        finally:
            ipc.close_stream()

    def _websocket(self, accept: IpcWebSocket) -> None:
        """Upgrade this connection to a WebSocket and run the route's session on it.

        The route already passed every check a request passes (Host, Origin, token,
        role); this only verifies the handshake itself. The session owns the socket on
        this thread until it returns, and counts against MAX_STREAMS like a feed does.
        """
        upgrade = str(self.headers.get("Upgrade") or "").lower()
        connection = str(self.headers.get("Connection") or "").lower()
        key = str(self.headers.get("Sec-WebSocket-Key") or "").strip()
        version = str(self.headers.get("Sec-WebSocket-Version") or "").strip()
        if upgrade != "websocket" or "upgrade" not in connection or not key:
            self._send(
                426,
                json.dumps(
                    {"error": "this route speaks WebSocket; send an Upgrade request"}
                ).encode("utf-8"),
                CONTENT_JSON,
                (("Upgrade", "websocket"), ("Sec-WebSocket-Version", "13")),
            )
            return
        if version != "13":
            self._send(
                426,
                b'{"error": "WebSocket version 13 only"}',
                CONTENT_JSON,
                (("Sec-WebSocket-Version", "13"),),
            )
            return
        ipc = cast("_ControlServer", self.server).kdx_ipc
        if not ipc.open_stream():
            self._reply(503, {"error": "too many open streams", "limit": MAX_STREAMS})
            return
        offered = offered_protocols(self.headers)
        chosen = next((item for item in accept.protocols if item in offered), "")
        try:
            self.send_response(101, "Switching Protocols")
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept_key(key))
            if chosen:
                self.send_header("Sec-WebSocket-Protocol", chosen)
            self.end_headers()
            self.wfile.flush()
            self.close_connection = True
            # The request timeout guards a stalled HTTP request; an idle WebSocket is normal.
            with contextlib.suppress(OSError):
                self.connection.settimeout(None)
            socket_ = WebSocket(
                cast("Any", self.rfile),
                cast("Any", self.wfile),
                self.connection,
                subprotocol=chosen,
            )
            try:
                accept.session(socket_)
            finally:
                socket_.close()
        except OSError as exc:
            if not _is_teardown_error(exc):
                raise
            self._note_socket_gone(exc, "websocket")
        finally:
            ipc.close_stream()

    def _write_stream(self, stream: IpcStream) -> None:
        chunks = iter(stream.chunks)
        try:
            self.send_response(200)
            self.send_header("Content-Type", stream.content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            for key, value in _with_security_headers(stream.headers, self.server):
                self.send_header(str(key), str(value))
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()
            for chunk in chunks:
                self.wfile.write(bytes(chunk))
                self.wfile.flush()
        except OSError as exc:
            if not _is_teardown_error(exc):
                raise
            self._note_socket_gone(exc, "stream")
        finally:
            close = getattr(chunks, "close", None)
            if callable(close):
                close()

    def _read_payload(self) -> Any:
        """Return the decoded JSON request body, or None when there is none.

        A body whose ``Content-Length`` exceeds :data:`MAX_IPC_PAYLOAD_BYTES` is
        refused with :data:`PAYLOAD_TOO_LARGE` before any of it is read, so an
        oversized request cannot exhaust the daemon memory. The caller answers
        with the status this returns; a body within the limit decodes as before.
        """
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return None
        if length > MAX_IPC_PAYLOAD_BYTES:
            return PAYLOAD_TOO_LARGE
        raw = self.rfile.read(length)
        return _decode(raw)

    def _reply(self, code: int, payload: Any, *, content_type: str = CONTENT_JSON) -> None:
        """Answer with a JSON body, the control plane's default rendering."""
        raw = json.dumps(payload, default=str).encode("utf-8")
        self._send(code, raw, content_type)

    def _send(
        self,
        code: int,
        raw: bytes,
        content_type: str,
        headers: Sequence[tuple[str, str]] = (),
        *,
        body: bool = True,
    ) -> None:
        """Write one response, whatever its media type, with the given headers.

        The client may stop reading, or the chassis may stop serving, between the status
        line and the body: a socket that closed mid-response is answered quietly here too.
        A 'Content-Length' in *headers* wins: a file answer streams its body afterwards.
        """
        try:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            if code != 304 and not any(str(key).lower() == "content-length" for key, _ in headers):
                self.send_header("Content-Length", str(len(raw)))
            renewal = with_renewal(headers, getattr(self, "_renewal", ()))
            for key, value in _with_security_headers(renewal, self.server):
                self.send_header(str(key), str(value))
            self.send_header("Connection", "close")
            # The header alone does not end the dispatch loop. A client that asked for
            # HTTP/1.1 keep-alive would leave this handler waiting for the next request
            # on a socket the chassis never reuses, so the handler says the same thing the
            # header says and the connection closes after this response.
            self.close_connection = True
            self.end_headers()
            if body and code != 304:
                self.wfile.write(raw)
        except OSError as exc:
            if not _is_teardown_error(exc):
                raise
            self._note_socket_gone(exc, f"response {code}")

    def _note_socket_gone(self, exc: OSError, where: str) -> None:
        """Say once that the socket closed underneath this response.

        A control plane that is stopping has decided to stop talking: a client that is
        still mid-request is the expected ending, so it is logged at debug level. The same
        socket error while the plane is running is worth one line to the operator.
        """
        ipc = getattr(self.server, "kdx_ipc", None)
        logger = getattr(ipc, "logger", None)
        if logger is None:
            return
        running = bool(getattr(ipc, "running", True))
        level = logger.warning if running else logger.debug
        message = "ipc socket closed mid-response" if running else "ipc socket closed at shutdown"
        level(message, path=str(getattr(self, "path", "")), where=where, error=str(exc))

    def log_message(self, format: str, *args: Any) -> None:
        """Route request logging to the chassis logger, never to stderr directly."""
        ipc = getattr(self.server, "kdx_ipc", None)
        if ipc is not None and ipc.logger is not None:
            ipc.logger.debug("ipc " + (format % args), path=getattr(self, "path", ""))


def _with_security_headers(headers: Iterable[tuple[str, str]], srv: Any) -> list[tuple[str, str]]:
    """Return *headers* plus every page safety header (http_files.page_headers) not set."""
    merged = [(str(key), str(value)) for key, value in headers]
    present = {key.lower() for key, _ in merged}
    merged.extend(item for item in page_headers(srv) if item[0].lower() not in present)
    return merged
