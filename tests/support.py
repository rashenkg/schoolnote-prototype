"""Shared test server: a fresh database, real sign-in, and CSRF tokens."""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import auth
import manage
from seed_demo import initialize_demo
from server import PortalHandler, PortalServer, connect

auth.ITERATIONS = 1000  # Hashing cost is irrelevant to behaviour and slows tests.
PASSWORD = "correct horse battery staple"
MARIA, DANIEL, CASEY = 1, 2, 3
NOAH, EMMA, LUCAS = 101, 102, 201
EMAILS = {role_email[0].split("@")[0].split(".")[0]: role_email[0] for role_email in manage.DEMO_ACCOUNTS}
EMAILS["sam"] = "dr.sam@example.test"


class QuietHandler(PortalHandler):
    def log_message(self, *_args):
        pass


class ServerTestCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "demo.sqlite3"
        initialize_demo(self.path)
        manage.create_demo_accounts(self.path)
        with connect(self.path) as db:
            db.execute("UPDATE accounts SET password_hash = ?, must_change_password = 0",
                       (auth.hash_password(PASSWORD),))
        self.server = PortalServer(("127.0.0.1", 0), self.path)
        self.server.RequestHandlerClass = QuietHandler
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.csrf = {}

    def request(self, path, method="GET", body=None, cookie=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        request_headers = dict(headers or {})
        if body is not None:
            body = json.dumps(body)
            request_headers["Content-Type"] = "application/json"
        if cookie:
            request_headers["Cookie"] = cookie
            if method == "POST" and cookie in self.csrf:
                request_headers.setdefault("X-CSRF-Token", self.csrf[cookie])
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        result = (response.status, dict(response.getheaders()), response.read())
        connection.close()
        return result

    def json(self, path, cookie, method="GET", body=None, expect=200):
        status, _, payload = self.request(path, method, body, cookie)
        self.assertEqual(status, expect, payload)
        return json.loads(payload)

    def sign_in(self, email, password=PASSWORD):
        status, headers, payload = self.request(
            "/api/auth/login", "POST", {"email": email, "password": password})
        self.assertEqual(status, 200, payload)
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        self.csrf[cookie] = self.json("/api/session", cookie)["csrf_token"]
        return cookie

    def login(self, name):
        return self.sign_in(EMAILS[name])

    def user_id(self, email):
        with connect(self.path) as db:
            return db.execute("SELECT user_id FROM accounts WHERE email = ?", (email,)).fetchone()[0]
