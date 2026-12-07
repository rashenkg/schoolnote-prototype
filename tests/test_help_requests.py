"""F9: parents send technical help requests and staff at their school answer them."""
import unittest

from support import ServerTestCase


class HelpRequestTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.maria = self.login("maria")
        self.casey = self.login("casey")

    def create(self, cookie=None, **changes):
        payload = {"category": "uploading", "subject": "Scan will not upload",
                   "message": "The page says the file could not be read."}
        payload.update(changes)
        status, _, body = self.request("/api/support", "POST", payload, cookie or self.maria)
        return status, body

    def created(self, cookie=None, **changes):
        return self.json("/api/support", cookie or self.maria, "POST", {
            "category": "uploading", "subject": "Scan will not upload",
            "message": "The page says the file could not be read.", **changes}, 201)["request"]

    def test_parent_sends_a_request_and_sees_it(self):
        request = self.created()
        self.assertEqual(request["status"], "open")
        self.assertEqual(request["campus_name"], "Maple Grove School")
        self.assertEqual([m["author_role"] for m in request["messages"]], ["parent"])
        listed = self.json("/api/support", self.maria)["requests"]
        self.assertEqual([r["request_id"] for r in listed], [request["request_id"]])
        self.assertEqual(listed[0]["message_count"], 1)

    def test_invalid_requests_are_refused_and_not_saved(self):
        for changes in ({"category": "billing"}, {"subject": "  "}, {"subject": "x" * 121},
                        {"message": ""}, {"message": "x" * 2001}, {"message": None}):
            with self.subTest(changes=changes):
                self.assertEqual(self.create(**changes)[0], 400)
        self.assertEqual(self.json("/api/support", self.maria)["requests"], [])

    def test_long_messages_with_accents_fit(self):
        request = self.created(message="é" * 2000)
        self.assertEqual(len(request["messages"][0]["body"]), 2000)

    def test_staff_reply_and_resolve(self):
        request_id = self.created()["request_id"]
        self.assertEqual(self.json("/api/staff/support", self.casey)["counts"]["open"], 1)
        detail = self.json(f"/api/staff/support/{request_id}", self.casey)["request"]
        self.assertEqual(detail["parent_email"], "maria@example.test")

        reply = self.json(f"/api/staff/support/{request_id}/messages", self.casey, "POST",
                          {"message": "Try saving the scan as a PDF."}, 201)
        self.assertEqual(reply["request"]["status"], "in_progress")
        follow_up = self.json(f"/api/support/{request_id}/messages", self.maria, "POST",
                              {"message": "That worked, thanks."}, 201)
        self.assertEqual(follow_up["request"]["status"], "in_progress")
        resolved = self.json(f"/api/staff/support/{request_id}/messages", self.casey, "POST",
                             {"message": "Glad it works.", "status": "resolved"}, 201)
        self.assertEqual(resolved["request"]["status"], "resolved")

        parent_view = self.json(f"/api/support/{request_id}", self.maria)["request"]
        self.assertEqual([m["author_role"] for m in parent_view["messages"]],
                         ["parent", "attendance_staff", "parent", "attendance_staff"])
        self.assertNotIn("parent_email", parent_view)
        self.assertEqual(self.request(f"/api/support/{request_id}/messages", "POST",
                                      {"message": "One more"}, self.maria)[0], 409)
        reopened = self.json(f"/api/staff/support/{request_id}/messages", self.casey, "POST",
                             {"message": "Reopening.", "status": "open"}, 201)
        self.assertEqual(reopened["request"]["status"], "open")
        self.assertEqual(self.request(f"/api/staff/support/{request_id}/messages", "POST",
                                      {"message": "x", "status": "closed"}, self.casey)[0], 400)

    def test_requests_stay_within_the_family_and_school(self):
        maria_request = self.created()["request_id"]
        daniel = self.login("daniel")
        daniel_request = self.created(daniel)
        self.assertEqual(daniel_request["campus_name"], "Riverbend School")
        self.assertEqual(self.request(f"/api/support/{maria_request}", cookie=daniel)[0], 404)
        self.assertEqual(self.request(f"/api/support/{maria_request}/messages", "POST",
                                      {"message": "hi"}, daniel)[0], 404)
        # Casey works at Maple Grove, so Daniel's Riverbend request is hidden from her.
        ids = [r["request_id"] for r in self.json("/api/staff/support", self.casey)["requests"]]
        self.assertEqual(ids, [maria_request])
        self.assertEqual(self.request(f"/api/staff/support/{daniel_request['request_id']}",
                                      cookie=self.casey)[0], 404)
        # Each role is refused on the other's routes, and doctors and admins on both.
        self.assertEqual(self.request("/api/staff/support", cookie=self.maria)[0], 403)
        self.assertEqual(self.request("/api/support", cookie=self.casey)[0], 403)
        for name in ("sam", "alex"):
            other = self.login(name)
            with self.subTest(role=name):
                self.assertEqual(self.request("/api/support", cookie=other)[0], 403)
                self.assertEqual(self.request("/api/staff/support", cookie=other)[0], 403)

    def test_signed_out_and_forged_requests_are_refused(self):
        self.assertEqual(self.request("/api/support")[0], 401)
        status = self.request("/api/support", "POST", {"category": "other", "subject": "x",
                              "message": "y"}, self.maria, headers={"X-CSRF-Token": "wrong"})[0]
        self.assertEqual(status, 403)

    def test_staff_status_filter(self):
        first = self.created()["request_id"]
        self.created(subject="Cannot sign in", category="sign_in")
        self.json(f"/api/staff/support/{first}/messages", self.casey, "POST",
                  {"message": "Fixed.", "status": "resolved"}, 201)
        resolved = self.json("/api/staff/support?status=resolved", self.casey)["requests"]
        self.assertEqual([r["request_id"] for r in resolved], [first])
        self.assertEqual(self.request("/api/staff/support?status=closed", cookie=self.casey)[0], 400)


if __name__ == "__main__":
    unittest.main()
