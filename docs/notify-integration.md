# Notify integration

ifinsure can hand email and SMS to [`ifinsta/notify`](https://github.com/ifinsta/notify)
using the rules of its Rust SDK, [`ifinsta/notify-plugin`](https://github.com/ifinsta/notify-plugin).
The SDK is Rust; ifinsure is Django, so `apps/notifications/notify/` is a **Python port of the
consumer-API client** (`send`, `get`, `health`), not a binding. It carries the SDK's contract
rules and is checked against the SDK's own golden vectors.

> **Status: sandbox-verified, not production certified.** Same as the SDK. A sandbox provider
> never delivers a real message, and Notify's live-provider certification is an upstream gate.
> Off by default.

## What is wired

| Piece | Where |
| --- | --- |
| notify/1 rules (validation, fingerprint, key derivation) | `apps/notifications/notify/contract.py` |
| Client (`send`, `get`, `health`) | `apps/notifications/notify/client.py` |
| Settings, fail-closed config, `manage.py check` rule | `apps/notifications/notify/config.py`, `checks.py` |
| Outbox model | `apps/notifications/models/outbox.py` (`NotifyOutbox`) |
| Dispatcher | `apps/notifications/services/notify_outbox_service.py` |
| Scheduler entry point | `python manage.py notify_dispatch` |
| Hook into existing delivery | `DeliveryService` (email and SMS channels only) |
| Operator view | Django admin, "Notify outbox" (read-only; re-send keeps the original key) |

With `NOTIFY_ENABLED` off, nothing changes for email (Django's mail backend). **SMS and push now
fail honestly** (`delivery_status=failed`, with a reason) instead of being recorded as delivered
by a placeholder that sent nothing.

## Turn it on

```
NOTIFY_ENABLED=true
NOTIFY_BASE_URL=https://notify.example.com   # an origin: HTTPS (HTTP only on loopback), no path
NOTIFY_API_KEY=...                            # workspace service key; server-side only, never logged
NOTIFY_EXPECT_SANDBOX=true                    # "true" for staging, "false" for production; never assumed
# optional
NOTIFY_TIMEOUT_SECONDS=10
NOTIFY_NAMESPACE=ifinsure
NOTIFY_DEFAULT_COUNTRY_CODE=254               # turns 0712 345 678 into +254712345678; empty = never guess
NOTIFY_MAX_ATTEMPTS=12
```

`python manage.py check` reports an error if any of these is missing or malformed, and
`notify_dispatch` refuses to run. Then schedule `python manage.py notify_dispatch` every minute
(cron or a systemd timer), or run it with `--loop`.

## The rules, and where each is enforced

1. **One key per business event, never per attempt.** The key is derived once when the row is
   created from `(event kind, event id, channel, recipient)` and stored. It matches
   `IdempotencyKey::derive` in the SDK byte for byte (tested against values printed by the Rust code).
2. **Never resend under a new key.** Every retry reuses the stored key. A conflict (`409`) is
   parked for a person, not retried with a fresh key.
3. **A timeout while sending is uncertain, not failure.** The row stays pending and the identical
   request is repeated later with backoff (or the server's `Retry-After`, capped at an hour).
   After `NOTIFY_MAX_ATTEMPTS` the row is parked, not dropped.
4. **Content never changes after creation.** Enqueueing the same event with different content
   raises `ContentChanged`; a row whose stored content no longer matches its fingerprint is
   parked and not sent. A changed message is a new event.
5. **Accepted is not delivered.** The user's notification stays `pending` until Notify reports.
   `sent` and `unknown` show as "sent" and are polled, never resent and never treated as failure.
   Only `failed` and `dead_letter` are failures. Polling stops after a budget and leaves the last
   honest status visible.
6. **Local validation first.** A bad recipient (for example `712345678`, which is not E.164) is
   recorded as `rejected / validation_error` without a network call.
7. **Responses are checked.** Redirects are refused, malformed or oversized bodies are never
   trusted (on send they are uncertain, so the same key is retried).
8. **Sandbox is explicit.** If the workspace mode differs from `NOTIFY_EXPECT_SANDBOX`, the message
   was still accepted: the row keeps its Notify id and is flagged `sandbox_mismatch`.
9. **Secrets stay server-side.** The key is redacted in `repr`, absent from errors and logs, never
   in a URL, and the browser never talks to Notify.

## Not done

- `inbox`, `list` and `plugins` from the SDK are not ported; ifinsure does not use them yet.
- No domain event (claim decided, application approved, invoice due) creates a notification yet.
  Today only notifications created through `NotificationService` reach Notify. Choosing which
  events message customers is a product decision.
- Push has no provider.
- Notify does not call back; ifinsure polls `get`.
- Nothing here has been run against a live provider or with real recipients.

## Verification

```sh
# offline: golden vectors, client over loopback HTTP, outbox, delivery, command
python manage.py test apps.notifications

# against a real Notify server in sandbox mode (needs a ifinsta/notify checkout at the commit
# pinned in notify-plugin's contract/compatibility.json, and a Rust toolchain)
NOTIFY_DIR=../notify tools/notify_e2e.sh
```

The golden vectors are a verbatim copy of `notify-plugin/contract/vectors/validation.json`
(`apps/notifications/notify/vectors/`, see `PROVENANCE.md`). A rule that is not in the vectors
goes upstream first.
