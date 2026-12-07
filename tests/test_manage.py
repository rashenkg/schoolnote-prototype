"""Terminal account setup."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  (sets the import path and a fast hash cost)
import auth
import manage
from common import connect


class ManageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = str(Path(temporary.name) / "demo.sqlite3")

    def run_command(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            manage.main(["--db", self.path, *args])
        return output.getvalue()

    def stored_hash(self, email):
        with connect(self.path) as db:
            return db.execute("SELECT password_hash FROM accounts WHERE email = ?", (email,)).fetchone()[0]

    def test_create_admin_and_reset_print_working_passwords(self):
        for command in (("create-admin", "ada@example.test", "--first-name", "Ada",
                         "--last-name", "Admin"), ("reset-password", "ada@example.test")):
            output = self.run_command(*command)
            password = output.splitlines()[0].rsplit(" ", 1)[1]
            self.assertTrue(auth.verify_password(password, self.stored_hash("ada@example.test")))

    def test_demo_accounts_run_twice_without_changes(self):
        self.run_command("demo-accounts")
        before = self.stored_hash("maria@example.test")
        self.assertIn("already exist", self.run_command("demo-accounts"))
        self.assertEqual(self.stored_hash("maria@example.test"), before)


if __name__ == "__main__":
    unittest.main()
