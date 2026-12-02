"""notify/1 wire rules, ported from the ifinsta/notify-plugin Rust SDK.

The contract belongs to ifinsta/notify. Nothing here is the source of truth:
``apps/notifications/tests/fixtures/notify_validation_vectors.json`` is the
shared golden vector file and the tests require this module to answer every
entry exactly as the Rust SDK and notify-core do, fingerprints included.

Lengths are UTF-8 bytes, as the contract says.
"""
from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

CONTRACT = "notify/1"
CHANNELS = ("email", "sms", "whatsapp", "in_app")

# Rust's char::is_whitespace / str::trim use Unicode White_Space, which is
# narrower than Python's str.isspace (that also accepts U+001C..U+001F).
_WHITE_SPACE = frozenset(
    list(range(0x09, 0x0E))
    + [0x20, 0x85, 0xA0, 0x1680]
    + list(range(0x2000, 0x200B))
    + [0x2028, 0x2029, 0x202F, 0x205F, 0x3000]
)


class ValidationError(ValueError):
    """A value was refused locally, before any network call."""


def _is_space(char: str) -> bool:
    return ord(char) in _WHITE_SPACE


def _trim(value: str) -> str:
    start, end = 0, len(value)
    while start < end and _is_space(value[start]):
        start += 1
    while end > start and _is_space(value[end - 1]):
        end -= 1
    return value[start:end]


def _has_control(value: str) -> bool:
    return any(unicodedata.category(char) == "Cc" for char in value)


def _byte_len(value: str) -> int:
    try:
        return len(value.encode("utf-8"))
    except UnicodeEncodeError as exc:  # lone surrogates cannot be sent
        raise ValidationError("text must be valid Unicode") from exc


def valid_identifier(value: object, limit: int) -> bool:
    """Delivery ids, tenants, cursors: ASCII letters, digits, ``_`` and ``-``."""
    if not isinstance(value, str) or not value or len(value) > limit:
        return False
    return all(c.isascii() and (c.isalnum() or c in "_-") for c in value)


def validate_endpoint(raw: object) -> str:
    """An origin: HTTPS, or HTTP on literal loopback; no credentials, path, query or fragment."""
    if not isinstance(raw, str):
        raise ValidationError("invalid endpoint")
    try:
        parts = urlsplit(raw)
        host = parts.hostname
        parts.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError as exc:
        raise ValidationError("invalid endpoint") from exc
    loopback = host in ("localhost", "127.0.0.1", "::1")
    if (
        parts.scheme not in ("https", "http")
        or (parts.scheme == "http" and not loopback)
        or not host
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or "?" in raw
        or parts.fragment
        or "#" in raw
        or parts.path not in ("", "/")
    ):
        raise ValidationError(
            "endpoint must be an HTTPS origin (HTTP allowed on loopback only), "
            "without credentials, paths, query or fragment"
        )
    return raw.rstrip("/")


@dataclass(frozen=True)
class Notification:
    """What a person receives. Field order fixes the serialized bytes and the fingerprint."""

    channel: str
    to: str
    subject: Optional[str]
    body: str

    @classmethod
    def from_dict(cls, value: object) -> "Notification":
        """Strict parse: exactly these fields, with these types."""
        if not isinstance(value, dict):
            raise ValidationError("notification must be an object")
        unknown = set(value) - {"channel", "to", "subject", "body"}
        if unknown:
            raise ValidationError("unknown notification field")
        channel, to, body = value.get("channel"), value.get("to"), value.get("body")
        subject = value.get("subject")
        if channel not in CHANNELS:
            raise ValidationError("unsupported channel")
        if not isinstance(to, str) or not isinstance(body, str):
            raise ValidationError("to and body must be strings")
        if subject is not None and not isinstance(subject, str):
            raise ValidationError("subject must be a string or null")
        return cls(channel, to, subject, body)

    def canonical_bytes(self) -> bytes:
        """The exact bytes sent and fingerprinted (compact JSON, fixed field order)."""
        text = json.dumps(
            {"channel": self.channel, "to": self.to, "subject": self.subject, "body": self.body},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        try:
            return text.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValidationError("text must be valid Unicode") from exc

    def fingerprint(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    def validate(self) -> None:
        to, body, subject = self.to, self.body, self.subject
        if (
            not to
            or _byte_len(to) > 254
            or _has_control(to)
            or _trim(to) != to
        ):
            raise ValidationError(
                "to must be a non-empty recipient, at most 254 bytes, without "
                "whitespace at its edges or control characters"
            )
        if not _trim(body) or _byte_len(body) > 32_768 or "\x00" in body:
            raise ValidationError("body must contain 1-32768 bytes without NUL characters")
        if subject is not None and (_byte_len(subject) > 200 or _has_control(subject)):
            raise ValidationError("subject must be at most 200 bytes without control characters")
        # Raw UTF-8 limits do not bound JSON escaping, so the encoded form is bounded too.
        if len(self.canonical_bytes()) > 65_000:
            raise ValidationError("encoded notification must be at most 65000 bytes")
        if self.channel == "email":
            local, at, domain = to.partition("@")
            labels = domain.split(".")
            if (
                not at
                or not local
                or not domain
                or "." not in domain
                or "@" in domain
                or any(not label for label in labels)
                or any(_is_space(char) for char in to)
            ):
                raise ValidationError("email recipient must be a single email address")
            if subject is None or not _trim(subject):
                raise ValidationError("email requires a subject")
        elif self.channel in ("sms", "whatsapp"):
            digits = to[1:] if to.startswith("+") else ""
            if (
                not 8 <= len(digits) <= 15
                or digits.startswith("0")
                or not all(c.isascii() and c.isdigit() for c in digits)
            ):
                raise ValidationError(
                    "phone recipient must use E.164 format, for example +254712345678"
                )


def derive_key(namespace: str, parts: list[str]) -> str:
    """A stable idempotency key from a namespace and the parts that identify one intent.

    Identical to ``IdempotencyKey::derive`` in the Rust SDK: parts are length-prefixed
    (8 bytes, big endian) before hashing, so ["ab", "c"] and ["a", "bc"] never collide.
    Derive it once per business event and reuse it for every retry.
    """
    if not valid_identifier(namespace, 48):
        raise ValidationError(
            "namespace must be 1-48 ASCII letters, digits, underscores or hyphens"
        )
    if not parts:
        raise ValidationError("at least one identifying part is required")
    digest = hashlib.sha256()
    for part in parts:
        raw = str(part).encode("utf-8")
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
    return f"{namespace}-{digest.hexdigest()}"


def validate_key(key: object) -> str:
    """1-128 printable ASCII characters (0x21-0x7E)."""
    if (
        not isinstance(key, str)
        or not key
        or len(key) > 128
        or not all(0x21 <= ord(c) <= 0x7E for c in key)
    ):
        raise ValidationError("idempotency key must contain 1-128 printable ASCII characters")
    return key
