#!/usr/bin/env python3
"""Serve the web application and consume the separate SchoolNote REST service.

This project never imports SQLite or the service's business functions. Every
API request crosses an HTTP connection to the configured loopback service.
"""
import argparse
import http.client
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

STATIC = Path(__file__).resolve().parent / "static"
MAX_REQUEST_BYTES = 5 * 1024 * 1024 * 4 // 3 + 8192
CONTENT_POLICY = ("default-src 'self'; script-src 'self'; style-src 'self'; "
                  "img-src 'self'; frame-src 'self'; object-src 'none'; "
                  "base-uri 'none'; frame-ancestors 'self'; form-action 'self'")


class WebServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, service_port=8001):
        if address[0] != "127.0.0.1":
            raise ValueError("This classroom application runs on 127.0.0.1 only.")
        if not 1 <= service_port <= 65535:
            raise ValueError("Service port must be between 1 and 65535.")
        self.service_port = service_port
        super().__init__(address, WebHandler)


class WebHandler(BaseHTTPRequestHandler):
    server_version = "SchoolNoteLab5Web"

    def respond(self, status, body, content_type="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", CONTENT_POLICY)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def validate_request(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts:
            self.respond(403, {"error": "Use the local address printed in Terminal."})
            return False
        if self.command == "POST":
            origin = self.headers.get("Origin")
            if (origin and origin not in {"http://" + host for host in hosts}) or \
                    self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.respond(403, {"error": "This request must come from the local web application."})
                return False
        return True

    def consume_service(self):
        # The upstream address is fixed to loopback. The request cannot choose
        # a remote destination or override the service Host header.
        connection = http.client.HTTPConnection("127.0.0.1", self.server.service_port, timeout=10)
        try:
            if self.headers.get("Transfer-Encoding"):
                return self.respond(400, {"error": "Send a request with Content-Length."})
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self.respond(400, {"error": "Invalid request length."})
            if length < 0:
                return self.respond(400, {"error": "Invalid request length."})
            if length > MAX_REQUEST_BYTES:
                return self.respond(413, {"error": "Request is too large."})
            body = self.rfile.read(length) if length else None
            headers = {}
            for name in ("Cookie", "Content-Type", "Accept"):
                if self.headers.get(name):
                    headers[name] = self.headers[name]
            if self.command == "POST":
                # The browser origin was checked above. This new HTTP request
                # comes from the consuming application to the service.
                headers["Origin"] = f"http://127.0.0.1:{self.server.service_port}"
            connection.request(self.command, self.path, body=body, headers=headers)
            response = connection.getresponse()
            result = response.read()
            extra = {name: response.getheader(name) for name in
                     ("Set-Cookie", "Content-Disposition") if response.getheader(name)}
            self.respond(response.status, result,
                         response.getheader("Content-Type", "application/octet-stream"), extra)
        except (OSError, http.client.HTTPException):
            self.respond(502, {"error": "The REST service is unavailable. Start service/server.py and retry."})
        finally:
            connection.close()

    def do_GET(self):
        if not self.validate_request():
            return
        path = urlsplit(self.path).path
        if path.startswith("/api/"):
            return self.consume_service()
        files = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
            "/api-demo": ("api-demo.html", "text/html; charset=utf-8"),
            "/api-demo.js": ("api-demo.js", "text/javascript; charset=utf-8"),
            "/api-demo.css": ("api-demo.css", "text/css; charset=utf-8"),
        }
        if path not in files:
            return self.respond(404, {"error": "Page not found."})
        filename, mime_type = files[path]
        try:
            self.respond(200, (STATIC / filename).read_bytes(), mime_type)
        except OSError:
            self.respond(500, {"error": "Could not load the web application."})

    def do_POST(self):
        if not self.validate_request():
            return
        if urlsplit(self.path).path.startswith("/api/"):
            return self.consume_service()
        self.respond(404, {"error": "Page not found."})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--service-port", type=int, default=8001)
    args = parser.parse_args()
    if not (1 <= args.port <= 65535 and 1 <= args.service_port <= 65535):
        parser.error("Ports must be between 1 and 65535.")
    if args.port == args.service_port:
        parser.error("Use different ports for the web application and REST service.")
    try:
        server = WebServer(("127.0.0.1", args.port), args.service_port)
    except OSError as exc:
        parser.exit(1, f"Cannot start web application: {exc}\n")
    print(f"Web application: http://127.0.0.1:{args.port}\n"
          f"REST service: http://127.0.0.1:{args.service_port}\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
