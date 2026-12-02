"""NotifyClient over real loopback HTTP: every rule from the notify-plugin README."""
import json
import secrets
import socket

from django.test import SimpleTestCase

from apps.notifications.notify import client as nc
from apps.notifications.notify.client import NotifyClient
from apps.notifications.notify.contract import Notification, ValidationError, derive_key
from apps.notifications.notify_fakeserver import FakeNotify, accepted, error, message

KEY = derive_key("ifinsure", ["claim.decided", "c1", "email", "a@example.com"])
SECRET = secrets.token_urlsafe(24)  # generated test-only loopback credential
MAIL = Notification("email", "a@example.com", "Hi", "Hello there")


def client(server, **kw):
    kw.setdefault("timeout", 2.0)
    return NotifyClient(server.url, SECRET, trust_env=False, **kw)


class SendTests(SimpleTestCase):
    def test_202_is_accepted_not_delivered_and_wire_format_is_exact(self):
        with FakeNotify() as server:
            result = client(server).send(MAIL, KEY)
        self.assertFalse(result.replayed)
        self.assertEqual(result.message.status, "queued")
        self.assertFalse(result.message.is_terminal)
        request = server.requests[0]
        self.assertEqual((request["method"], request["path"]), ("POST", "/v1/notifications"))
        self.assertEqual(request["headers"]["authorization"], f"Bearer {SECRET}")
        self.assertEqual(request["headers"]["idempotency-key"], KEY)
        self.assertEqual(request["body"], MAIL.canonical_bytes())  # the exact fingerprinted bytes
        self.assertEqual(json.loads(request["body"])["subject"], "Hi")

    def test_200_is_an_identical_replay(self):
        with FakeNotify(lambda r: accepted(replayed=True)) as server:
            self.assertTrue(client(server).send(MAIL, KEY).replayed)

    def test_changed_content_under_a_used_key_is_a_conflict_not_retryable(self):
        with FakeNotify(lambda r: error(409, "idempotency_conflict")) as server:
            with self.assertRaises(nc.IdempotencyConflict) as ctx:
                client(server).send(MAIL, KEY)
        self.assertFalse(ctx.exception.retry_same_key)

    def test_429_is_retry_same_key_with_capped_retry_after(self):
        with FakeNotify(lambda r: error(429, "queue_full", headers={"Retry-After": "999999"})) as server:
            with self.assertRaises(nc.QueueFull) as ctx:
                client(server).send(MAIL, KEY)
        self.assertTrue(ctx.exception.retry_same_key)
        self.assertEqual(ctx.exception.retry_after, 3600)

    def test_5xx_is_retry_same_key(self):
        with FakeNotify(lambda r: error(503, "unavailable")) as server:
            with self.assertRaises(nc.Unavailable) as ctx:
                client(server).send(MAIL, KEY)
        self.assertTrue(ctx.exception.retry_same_key)

    def test_4xx_refusals_keep_the_engine_code_and_cannot_be_retried(self):
        for code in ("validation_error", "unsupported_channel", "recipient_suppressed"):
            with self.subTest(code=code), FakeNotify(lambda r, c=code: error(422, c, "no")) as server:
                with self.assertRaises(nc.Rejected) as ctx:
                    client(server).send(MAIL, KEY)
                self.assertEqual(ctx.exception.error_code, code)
                self.assertFalse(ctx.exception.retry_same_key)

    def test_401_and_403(self):
        with FakeNotify(lambda r: error(401, "unauthorized")) as server:
            with self.assertRaises(nc.Unauthorized):
                client(server).send(MAIL, KEY)
        with FakeNotify(lambda r: error(403, "forbidden", "no")) as server:
            with self.assertRaises(nc.Forbidden):
                client(server).send(MAIL, KEY)

    def test_timeout_while_sending_is_uncertain_not_failure(self):
        with FakeNotify(lambda r: accepted() + (1.0,)) as server:
            with self.assertRaises(nc.Uncertain) as ctx:
                client(server, timeout=0.2).send(MAIL, KEY)
        self.assertTrue(ctx.exception.retry_same_key)

    def test_refused_connection_is_transport_and_still_same_key(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()  # nothing listens here now
        with self.assertRaises(nc.Transport) as ctx:
            NotifyClient(f"http://127.0.0.1:{port}", SECRET, timeout=1, trust_env=False).send(MAIL, KEY)
        self.assertTrue(ctx.exception.retry_same_key)

    def test_a_redirect_is_refused_never_followed(self):
        with FakeNotify(lambda r: (302, {"Location": "http://127.0.0.1:1/steal"}, "")) as server:
            with self.assertRaises(nc.Protocol):
                client(server).send(MAIL, KEY)
        self.assertEqual(len(server.requests), 1)

    def test_malformed_or_mismatched_success_is_uncertain(self):
        bad = [
            (202, {}, "not json"),
            (202, {}, json.dumps({"data": message(), "replayed": True})),                # replayed disagrees with status
            (202, {}, json.dumps({"data": message(channel="sms"), "replayed": False})),  # wrong channel
            (202, {}, json.dumps({"data": message(id="bad id"), "replayed": False})),    # bad id
            (202, {}, json.dumps({"data": {"id": "ntf_1"}, "replayed": False})),         # missing fields
        ]
        for response in bad:
            with self.subTest(body=response[2][:40]), FakeNotify(lambda r, x=response: x) as server:
                with self.assertRaises(nc.Uncertain) as ctx:
                    client(server).send(MAIL, KEY)
                self.assertTrue(ctx.exception.retry_same_key)

    def test_oversized_response_is_uncertain_when_sending_protocol_when_reading(self):
        huge = json.dumps({"data": message(), "replayed": False, "pad": "x" * (1024 * 1024 + 10)})
        with FakeNotify(lambda r: (202, {}, huge)) as server:
            with self.assertRaises(nc.Uncertain):
                client(server).send(MAIL, KEY)
            with self.assertRaises(nc.Protocol):
                client(server).get("ntf_1")

    def test_sandbox_mismatch_carries_the_accepted_message_id(self):
        with FakeNotify(lambda r: accepted(message(id="ntf_live", sandbox=False))) as server:
            with self.assertRaises(nc.SandboxMismatch) as ctx:
                client(server, expect_sandbox=True).send(MAIL, KEY)
        self.assertEqual(ctx.exception.message_id, "ntf_live")
        self.assertFalse(ctx.exception.retry_same_key)
        with FakeNotify(lambda r: accepted(message(sandbox=True))) as server:
            client(server, expect_sandbox=True).send(MAIL, KEY)  # matches: fine

    def test_bad_content_is_refused_locally_with_no_request(self):
        with FakeNotify() as server:
            with self.assertRaises(ValidationError):
                client(server).send(Notification("sms", "0712345678", None, "x"), KEY)
            with self.assertRaises(ValidationError):
                client(server).send(MAIL, "bad key")
        self.assertEqual(server.requests, [])


class ReadTests(SimpleTestCase):
    def detail(self, id="ntf_1", status="delivered"):
        return (200, {}, json.dumps({"data": message(id=id, status=status), "events": [{"id": 1, "status": status, "code": "ok", "created_at": 1}]}))

    def test_get_returns_status_and_timeline(self):
        with FakeNotify(lambda r: self.detail()) as server:
            result = client(server).get("ntf_1")
        self.assertTrue(result.message.is_terminal)
        self.assertEqual(len(result.events), 1)
        self.assertEqual(server.requests[0]["path"], "/v1/notifications/ntf_1")

    def test_sent_and_unknown_are_not_terminal(self):
        for status in ("queued", "sending", "sent", "unknown", "retry_wait"):
            with self.subTest(status=status), FakeNotify(lambda r, s=status: self.detail(status=s)) as server:
                self.assertFalse(client(server).get("ntf_1").message.is_terminal)
        for status in ("delivered", "failed", "dead_letter"):
            with self.subTest(status=status), FakeNotify(lambda r, s=status: self.detail(status=s)) as server:
                self.assertTrue(client(server).get("ntf_1").message.is_terminal)

    def test_id_mismatch_is_a_protocol_violation_and_404_is_not_found(self):
        with FakeNotify(lambda r: self.detail(id="ntf_other")) as server:
            with self.assertRaises(nc.Protocol):
                client(server).get("ntf_1")
        with FakeNotify(lambda r: error(404, "not_found")) as server:
            with self.assertRaises(nc.NotFound):
                client(server).get("ntf_1")

    def test_ids_that_could_escape_the_path_are_refused_locally(self):
        with FakeNotify() as server:
            for bad in ("../x", "a/b", "", "é"):
                with self.subTest(id=bad), self.assertRaises(ValidationError):
                    client(server).get(bad)
        self.assertEqual(server.requests, [])

    def test_health_does_not_send_the_key(self):
        with FakeNotify(lambda r: (200, {}, "{}")) as server:
            client(server).health()
        self.assertNotIn("authorization", server.requests[0]["headers"])


class SecretHandlingTests(SimpleTestCase):
    def test_key_is_never_in_repr_or_error_text(self):
        with FakeNotify(lambda r: error(500, "boom")) as server:
            c = client(server)
            self.assertNotIn(SECRET, repr(c))
            with self.assertRaises(nc.NotifyError) as ctx:
                c.send(MAIL, KEY)
        self.assertNotIn(SECRET, str(ctx.exception))

    def test_construction_is_strict(self):
        for url in ("http://example.com", "https://example.com/path", "https://u:p@example.com"):
            with self.subTest(url=url), self.assertRaises(ValidationError):
                NotifyClient(url, SECRET)
        for key in ("", "has space", "k" * 513):
            with self.subTest(key=key[:5]), self.assertRaises(ValidationError):
                NotifyClient("https://notify.example.com", key)
        with self.assertRaises(ValidationError):
            NotifyClient("https://notify.example.com", SECRET, timeout=121)
