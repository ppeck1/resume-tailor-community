"""Launch the local browser workspace."""

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
import os
from pathlib import Path
from secrets import compare_digest, token_hex
from threading import RLock
from urllib.parse import urlsplit
import webbrowser

from pydantic import ValidationError

from .contracts import Contract, Line, canonical_json_bytes
from .operator_review import _local_review_lock
from .workspace import Draft, HistoryImport, ReleaseConfirmation, ReviewConfirmation, Workspace


class SaveRequest(Contract):
    version: Line
    draft: Draft


class ImportRequest(Contract):
    version: Line
    profile: HistoryImport


STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/history-template.json": ("history-template.json", "application/json; charset=utf-8"),
}
MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain; charset=utf-8",
}
MAX_BODY = 4 * 1024 * 1024


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, workspace: Workspace, port: int = 0):
        super().__init__(("127.0.0.1", port), LocalHandler)
        self.workspace = workspace
        self.token = token_hex(32)
        self.operation = RLock()
        self.authority = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.authority}"


class LocalHandler(BaseHTTPRequestHandler):
    server: LocalServer

    def log_message(self, format, *args):
        # User input, local paths and session details stay out of request logs.
        return

    def send(self, status, payload: bytes, content_type: str, *, disposition=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN" if disposition == "inline" else "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        frame_ancestors = "'self'" if disposition == "inline" else "'none'"
        self.send_header("Content-Security-Policy",
                         f"default-src 'self'; object-src 'none'; frame-ancestors {frame_ancestors}; "
                         "base-uri 'none'; form-action 'none'")
        if disposition:
            self.send_header("Content-Disposition", disposition)
        try:
            self.end_headers()
            self.wfile.write(payload)
        except ConnectionError:
            # A browser can leave the preview while a file is being sent.
            return

    def json(self, status, payload):
        self.send(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def trusted_host(self):
        return self.headers.get("Host") == self.server.authority

    def do_GET(self):
        if not self.trusted_host():
            self.json(HTTPStatus.FORBIDDEN, {"error": "Open the app using its local address."})
            return
        path = urlsplit(self.path).path
        try:
            if path in STATIC:
                filename, content_type = STATIC[path]
                payload = files("resume_tailor").joinpath("web", filename).read_bytes()
                if filename == "index.html":
                    payload = payload.replace(b"LOCAL_SESSION_TOKEN", self.server.token.encode())
                disposition = ('attachment; filename="history-template.json"'
                               if filename == "history-template.json" else None)
                self.send(HTTPStatus.OK, payload, content_type, disposition=disposition)
            elif path == "/api/state":
                with self.server.operation:
                    response = self.server.workspace.state()
                self.json(HTTPStatus.OK, response)
            elif path == "/history-backup.json":
                with self.server.operation:
                    payload = canonical_json_bytes(self.server.workspace.history_backup())
                self.send(HTTPStatus.OK, payload, "application/json; charset=utf-8",
                          disposition='attachment; filename="resume-tailor-history.json"')
            elif path.startswith("/files/"):
                _, _, stage, identifier, format_ = path.split("/")
                with self.server.operation:
                    payload = self.server.workspace.file(stage, identifier, format_)
                disposition = "inline" if stage == "preview" and format_ == "pdf" else (
                    f'attachment; filename="resume{("-preview" if stage == "preview" else "")}.{format_}"'
                )
                self.send(HTTPStatus.OK, payload, MIME[format_], disposition=disposition)
            else:
                self.json(HTTPStatus.NOT_FOUND, {"error": "That page was not found."})
        except (ValueError, KeyError, OSError):
            self.json(HTTPStatus.NOT_FOUND, {"error": "This file or workspace view is unavailable. Refresh the review."})

    def do_POST(self):
        if (not self.trusted_host() or self.headers.get("Origin", self.server.origin) != self.server.origin
                or not compare_digest(self.headers.get("X-Resume-Tailor-Session", "").encode(), self.server.token.encode())):
            self.json(HTTPStatus.FORBIDDEN, {"error": "Open this action in the local Resume Tailor window."})
            return
        path = urlsplit(self.path).path
        models = {
            "/api/draft": SaveRequest, "/api/history/import": ImportRequest,
            "/api/preview": ReviewConfirmation, "/api/release": ReleaseConfirmation,
        }
        model = models.get(path)
        if not model:
            self.json(HTTPStatus.NOT_FOUND, {"error": "That action was not found."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY or self.headers.get_content_type() != "application/json":
                raise ValueError("This request is empty, too large, or has the wrong format.")
            request = model.model_validate_json(self.rfile.read(length))
            with self.server.operation:
                workspace = self.server.workspace
                if path == "/api/draft":
                    result = workspace.save(request.version, request.draft)
                elif path == "/api/history/import":
                    result = workspace.import_history(request.version, request.profile)
                elif path == "/api/preview":
                    result = workspace.make_preview(request)
                else:
                    result = workspace.publish(request)
            self.json(HTTPStatus.OK, result)
        except ValidationError as error:
            item = error.errors(include_input=False, include_url=False)[0]
            field = " / ".join(str(part) for part in item["loc"])
            message = item["msg"].removeprefix("Value error, ")
            self.json(HTTPStatus.BAD_REQUEST, {"error": f"{field}: {message}" if field else message})
        except ValueError as error:
            self.json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        except (OSError, KeyError):
            self.json(HTTPStatus.CONFLICT, {"error": "The local files could not be read or saved. Refresh and try again."})
        except ImportError:
            self.json(HTTPStatus.CONFLICT, {"error": "Install Resume Tailor with its documents extra to render PDF and Word."})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="resume-tailor", description="Open the local Resume Tailor workspace.")
    default = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "Resume Tailor"
    parser.add_argument("--workspace", type=Path, default=default, help="Local folder for private work.")
    parser.add_argument("--no-browser", action="store_true", help="Print the local address without opening a browser.")
    args = parser.parse_args(argv)
    try:
        workspace = Workspace(args.workspace)
        with _local_review_lock(workspace.root), LocalServer(workspace) as server:
            print(f"Resume Tailor: {server.origin}", flush=True)
            print("Keep this window open while you work. Press Ctrl+C to close it.", flush=True)
            if not args.no_browser:
                webbrowser.open(server.origin)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError) as error:
        parser.exit(1, f"Resume Tailor: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
