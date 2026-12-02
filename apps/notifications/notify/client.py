"""Server-side client for the Notify consumer API.

Rules carried over from the notify-plugin SDK (README, "The rules the SDK enforces"):

1. Every send carries an idempotency key; Notify deduplicates on it.
2. Never resend under a new key. When ``error.retry_same_key`` is true, repeat the
   identical request with the identical key.
3. A timeout while sending is *uncertain*, not failure.
4. ``unknown`` and ``sent`` are not failure; only ``failed`` and ``dead_letter`` are.
5. Content is validated locally with the engine's exact rules.
6. Responses are checked; a redirect, a malformed or oversized body is never trusted.
7. Sandbox is explicit: ``expect_sandbox`` turns a sandbox/live mix-up into an error
   that still carries the accepted message id.

The workspace key can read every recipient's inbox. It never leaves the server and is
never logged, placed in a URL, or included in an error message.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

import requests
from urllib3.exceptions import ConnectTimeoutError, NewConnectionError

from .contract import (
    Notification,
    ValidationError,
    valid_identifier,
    validate_endpoint,
    validate_key,
)

JSON_LIMIT = 1024 * 1024
MAX_RETRY_AFTER = 3600
TERMINAL = frozenset({"delivered", "failed", "dead_letter"})


class NotifyError(Exception):
    """Base for everything that can go wrong talking to Notify."""

    code = "notify_error"
    retry_same_key = False

    def __init__(self, message: str = "", *, status: Optional[int] = None):
        super().__init__(message or self.code)
        self.status = status


class Unauthorized(NotifyError):
    code = "unauthorized"


class Forbidden(NotifyError):
    code = "forbidden"

    def __init__(self, message: str = "", *, error_code: str = "forbidden", status: int = 403):
        super().__init__(message, status=status)
        self.error_code = error_code


class NotFound(NotifyError):
    code = "not_found"


class IdempotencyConflict(NotifyError):
    """409: this key was already used with different content."""

    code = "idempotency_conflict"


class QueueFull(NotifyError):
    """429: retry the same request later."""

    code = "queue_full"
    retry_same_key = True

    def __init__(self, message: str = "", *, retry_after: Optional[int] = None):
        super().__init__(message, status=429)
        self.retry_after = retry_after


class Rejected(NotifyError):
    """4xx: the engine refused the content (validation_error, unsupported_channel,
    recipient_suppressed ...). Retrying cannot help."""

    def __init__(self, message: str = "", *, status: int, error_code: str):
        super().__init__(message, status=status)
        self.error_code = error_code
        self.code = error_code


class Unavailable(NotifyError):
    """5xx: the engine could not persist or reach a dependency."""

    code = "unavailable"
    retry_same_key = True


class Uncertain(NotifyError):
    """The request may or may not have been accepted (timeout, dropped connection,
    malformed success). Repeat the identical request with the identical key."""

    code = "uncertain"
    retry_same_key = True


class Transport(NotifyError):
    """The request never reached the engine, or a read call failed in transit."""

    code = "transport"
    retry_same_key = True


class Protocol(NotifyError):
    """The engine answered in a way the contract does not allow."""

    code = "protocol_violation"


class SandboxMismatch(NotifyError):
    """The workspace mode differs from what the client expects. The message WAS accepted."""

    code = "sandbox_mismatch"

    def __init__(self, *, expected: bool, actual: bool, message_id: str):
        super().__init__(
            f"workspace sandbox={actual} but client expects sandbox={expected} "
            f"(message {message_id} was accepted)"
        )
        self.expected, self.actual, self.message_id = expected, actual, message_id


@dataclass(frozen=True)
class Message:
    """What Notify records about one notification. The body is never returned."""

    id: str
    channel: str
    to: str
    subject: Optional[str]
    status: str
    sandbox: bool
    created_at: int
    attempts: int

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL

    @classmethod
    def parse(cls, raw: object) -> "Message":
        if not isinstance(raw, dict):
            raise ValueError("message must be an object")
        subject = raw.get("subject")
        values = (raw["id"], raw["channel"], raw["to"], raw["status"])
        if not all(isinstance(v, str) for v in values):
            raise ValueError("message text fields must be strings")
        if subject is not None and not isinstance(subject, str):
            raise ValueError("subject must be a string or null")
        if not isinstance(raw["sandbox"], bool):
            raise ValueError("sandbox must be a boolean")
        for key in ("created_at", "attempts"):
            if isinstance(raw[key], bool) or not isinstance(raw[key], int):
                raise ValueError(f"{key} must be an integer")
        return cls(raw["id"], raw["channel"], raw["to"], subject, raw["status"],
                   raw["sandbox"], raw["created_at"], raw["attempts"])


@dataclass(frozen=True)
class Accepted:
    message: Message
    #: True when this key had already been accepted with identical content.
    replayed: bool


@dataclass(frozen=True)
class Detail:
    message: Message
    events: list


def _connect_failure(exc: BaseException) -> bool:
    """True only when the request provably never left this machine."""
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return True
    for arg in getattr(exc, "args", ()):
        reason = getattr(arg, "reason", arg)
        if isinstance(reason, (NewConnectionError, ConnectTimeoutError)):
            return True
    return False




class NotifyClient:
    """``NotifyClient("https://notify.ifinsta.com", key, expect_sandbox=False)``."""

    def __init__(
        self,
        base_url: str,
        service_key: str,
        *,
        timeout: float = 10.0,
        expect_sandbox: Optional[bool] = None,
        trust_env: bool = True,
        session: Optional[requests.Session] = None,
    ):
        self._base = validate_endpoint(base_url)
        if (
            not isinstance(service_key, str)
            or not service_key
            or len(service_key) > 512
            or not all(0x21 <= ord(c) <= 0x7E for c in service_key)
        ):
            raise ValidationError("service key is empty or malformed")
        if not 0.001 <= timeout <= 120:
            raise ValidationError("timeout must be between 1 ms and 120 s")
        self._key = service_key
        self._timeout = timeout
        self._expect_sandbox = expect_sandbox
        self._session = session or requests.Session()
        self._session.trust_env = trust_env

    def __repr__(self) -> str:  # never show the key
        return f"NotifyClient(base={self._base!r}, key='<redacted>', expect_sandbox={self._expect_sandbox!r})"

    # -- consumer API -------------------------------------------------------

    def send(self, notification: Notification, key: str) -> Accepted:
        """Persist and queue a notification. 202 means durably accepted, never delivered.

        Safe to repeat: when this raises an error whose ``retry_same_key`` is true,
        call again with the same key and the same content.
        """
        notification.validate()
        validate_key(key)
        status, headers, body = self._call(
            "POST", "/v1/notifications", sending=True,
            data=notification.canonical_bytes(), idempotency_key=key,
        )
        if status not in (200, 202):
            raise self._error_from(status, headers, body)
        replayed = status == 200

        def malformed(why: str) -> Uncertain:
            return Uncertain(
                f"the engine answered {status} but {why}; repeat the request with the same key"
            )

        try:
            payload = json.loads(body)
            if not isinstance(payload, dict) or not isinstance(payload.get("replayed"), bool):
                raise ValueError
            message = Message.parse(payload["data"])
        except (ValueError, KeyError, TypeError):
            raise malformed("the response body was malformed") from None
        if (
            payload["replayed"] != replayed
            or not valid_identifier(message.id, 100)
            or message.channel != notification.channel
        ):
            raise malformed("the response did not match the request")
        self._check_sandbox(message)
        return Accepted(message, payload["replayed"])

    def get(self, notification_id: str) -> Detail:
        """Status and durable event timeline for one notification."""
        if not valid_identifier(notification_id, 100):
            raise ValidationError("notification id must be 1-100 ASCII letters, digits, _ or -")
        status, headers, body = self._call("GET", f"/v1/notifications/{notification_id}")
        payload = self._ok_json(status, headers, body)
        try:
            message = Message.parse(payload["data"])
            events = payload["events"]
            if not isinstance(events, list):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise Protocol("the response body was malformed") from None
        if message.id != notification_id:
            raise Protocol("response id does not match the request")
        self._check_sandbox(message)
        return Detail(message, events)

    def health(self) -> None:
        """Process liveness only; makes no claim about provider health. The key is not sent."""
        status, headers, body = self._call("GET", "/health", authorize=False, limit=4096)
        if status != 200:
            err = self._error_from(status, headers, body)
            if isinstance(err, Unauthorized):
                raise Protocol("health endpoint demanded credentials")
            raise err

    # -- internals ----------------------------------------------------------

    def _check_sandbox(self, message: Message) -> None:
        if self._expect_sandbox is not None and self._expect_sandbox != message.sandbox:
            raise SandboxMismatch(
                expected=self._expect_sandbox, actual=message.sandbox, message_id=message.id
            )

    def _ok_json(self, status: int, headers, body: bytes) -> dict:
        if status != 200:
            raise self._error_from(status, headers, body)
        try:
            payload = json.loads(body)
        except ValueError:
            raise Protocol("the response body was malformed") from None
        if not isinstance(payload, dict):
            raise Protocol("the response body was malformed")
        return payload

    def _call(
        self,
        method: str,
        path: str,
        *,
        sending: bool = False,
        data: Optional[bytes] = None,
        idempotency_key: Optional[str] = None,
        authorize: bool = True,
        limit: int = JSON_LIMIT,
    ):
        headers = {"User-Agent": "ifinsure-notify/1", "Accept": "application/json"}
        if authorize:
            headers["Authorization"] = f"Bearer {self._key}"
        if data is not None:
            headers["Content-Type"] = "application/json"
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key

        def fail(exc: BaseException, what: str):
            if sending and not _connect_failure(exc):
                return Uncertain(what)
            return Transport(what)

        try:
            response = self._session.request(
                method,
                self._base + path,
                headers=headers,
                data=data,
                timeout=(min(self._timeout, 5.0), self._timeout),
                allow_redirects=False,  # a redirect is refused, never followed
                stream=True,
            )
        except requests.exceptions.Timeout as exc:
            raise fail(exc, "the request timed out") from None
        except requests.exceptions.RequestException as exc:
            # Never include str(exc): it can echo the URL.
            raise fail(exc, "could not connect" if _connect_failure(exc) else "the request failed") from None

        try:
            declared = response.headers.get("Content-Length")
            if declared is not None and declared.isdigit() and int(declared) > limit:
                raise self._too_large(sending)
            chunks, size = [], 0
            try:
                for chunk in response.iter_content(chunk_size=8192):
                    size += len(chunk)
                    if size > limit:
                        raise self._too_large(sending)
                    chunks.append(chunk)
            except requests.exceptions.RequestException as exc:
                raise fail(exc, "the response was interrupted") from None
        finally:
            response.close()
        return response.status_code, response.headers, b"".join(chunks)

    @staticmethod
    def _too_large(sending: bool) -> NotifyError:
        why = "the response exceeded its size limit"
        return Uncertain(why) if sending else Protocol(why)

    @staticmethod
    def _error_from(status: int, headers, body: bytes) -> NotifyError:
        code, message = "unknown", ""
        try:
            envelope = json.loads(body)["error"]
            code, message = str(envelope["code"]), str(envelope.get("message", ""))
        except (ValueError, KeyError, TypeError):
            pass
        if status == 401:
            return Unauthorized()
        if status == 403:
            return Forbidden(message, error_code=code)
        if status == 404:
            return NotFound()
        if status == 409 and code == "idempotency_conflict":
            return IdempotencyConflict()
        if status == 429:
            retry_after = None
            raw = (headers.get("Retry-After") or "").strip()
            if raw.isdigit():
                retry_after = min(int(raw), MAX_RETRY_AFTER)
            return QueueFull(retry_after=retry_after)
        if 400 <= status <= 499:
            return Rejected(message, status=status, error_code=code)
        if 500 <= status <= 599:
            return Unavailable(f"service unavailable ({status} {code})", status=status)
        return Protocol(f"unexpected status {status}")
