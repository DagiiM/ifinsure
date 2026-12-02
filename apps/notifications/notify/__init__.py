"""Client for ifinsta/notify (contract notify/1), following the notify-plugin SDK's rules.

The Rust SDK, ``ifinsta/notify-plugin``, is the reference. This is a Python port of
the consumer-API client for the parts ifinsure uses: ``send``, ``get`` and ``health``.
It is sandbox-verified only, exactly like the SDK it follows.
"""
from .client import (  # noqa: F401
    Accepted,
    Detail,
    Message,
    NotifyClient,
    NotifyError,
)
from .contract import Notification, ValidationError, derive_key  # noqa: F401
