"""The Python notify/1 rules must answer every shared golden vector exactly as the
Rust SDK and notify-core do (valid/invalid, and the pinned SHA-256 fingerprints)."""
import hashlib
import json
from pathlib import Path

from django.test import SimpleTestCase

from apps.notifications.notify.contract import (
    Notification,
    ValidationError,
    derive_key,
    valid_identifier,
    validate_endpoint,
    validate_key,
)

VECTORS = Path(__file__).parent / "notify" / "vectors" / "validation.json"
PINNED_SHA256 = "c386443022b24f7adec81fa5bc7aeb1be1934d36d4e4a6819a79a5dadb9880ff"


def expand(value):
    if isinstance(value, dict) and set(value) == {"$repeat"}:
        text, count = value["$repeat"]
        return text * count
    if isinstance(value, dict):
        return {k: expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand(v) for v in value]
    return value


def load():
    return json.loads(VECTORS.read_text(encoding="utf-8"))


class VectorFileTests(SimpleTestCase):
    def test_vendored_file_is_the_pinned_one(self):
        digest = hashlib.sha256(VECTORS.read_bytes()).hexdigest()
        self.assertEqual(digest, PINNED_SHA256, "vectors changed: update PROVENANCE.md and the pin deliberately")

    def test_contract_version(self):
        self.assertEqual(load()["contract"], "notify/1")


class GoldenVectorTests(SimpleTestCase):
    def test_identifiers(self):
        for entry in load()["identifier"]:
            value = expand(entry["value"])
            with self.subTest(value=str(value)[:40]):
                self.assertEqual(valid_identifier(value, entry["limit"]), entry["valid"])

    def test_endpoints(self):
        for entry in load()["endpoint"]:
            with self.subTest(value=entry["value"]):
                try:
                    validate_endpoint(entry["value"])
                    valid = True
                except ValidationError:
                    valid = False
                self.assertEqual(valid, entry["valid"])

    def test_notifications_and_fingerprints(self):
        pinned = 0
        for entry in load()["notification"]:
            with self.subTest(name=entry["name"]):
                try:
                    notification = Notification.from_dict(expand(entry["value"]))
                    notification.validate()
                    valid = True
                except ValidationError:
                    notification, valid = None, False
                self.assertEqual(valid, entry["valid"])
                if "fingerprint" in entry:
                    self.assertIsNotNone(notification)
                    self.assertEqual(notification.fingerprint(), entry["fingerprint"])
                    pinned += 1
        self.assertGreaterEqual(pinned, 10, "vectors must pin fingerprints")


class KeyTests(SimpleTestCase):
    def test_derive_is_stable_and_length_prefixed(self):
        a = derive_key("ifinsure", ["ab", "c"])
        b = derive_key("ifinsure", ["a", "bc"])
        self.assertNotEqual(a, b)
        self.assertEqual(a, derive_key("ifinsure", ["ab", "c"]))
        self.assertLessEqual(len(a), 113)
        self.assertEqual(validate_key(a), a)

    def test_derive_matches_the_rust_sdk(self):
        # Values printed by notify_plugin::IdempotencyKey::derive in the Rust SDK
        # (ifinsta/notify-plugin b1c372c), including a multibyte part.
        self.assertEqual(
            derive_key("property", ["rent.reminder", "inv_1042", "2026-12"]),
            "property-9ad4edf314f13cf562112857838bd24f109eb8dc6bdebc07739f2dcba7a9a544",
        )
        self.assertEqual(
            derive_key("ifinsure", ["claim.decided", "\u00e9-\u00fcn\u00ef", "email", "a@example.com"]),
            "ifinsure-87ee0ee950dea5d8d7193ca0286f8e7ef8fe2354b74b37ec0362fcb86c320319",
        )

    def test_bad_namespace_parts_and_keys(self):
        for namespace, parts in (("bad ns", ["x"]), ("", ["x"]), ("n" * 49, ["x"]), ("ok", [])):
            with self.subTest(namespace=namespace, parts=parts), self.assertRaises(ValidationError):
                derive_key(namespace, parts)
        for key in ("", "a b", "é", "k" * 129, None):
            with self.subTest(key=key), self.assertRaises(ValidationError):
                validate_key(key)
