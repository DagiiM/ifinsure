"""Encrypted integration configuration fields; application-managed key rotation."""
import json
from cryptography.fernet import Fernet, MultiFernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models

PREFIX = "fernet:v1:"

def _cipher():
    keys = getattr(settings, "INTEGRATION_ENCRYPTION_KEYS", [])
    if not keys:
        raise ImproperlyConfigured("Set INTEGRATION_ENCRYPTION_KEYS before storing integration secrets")
    try:
        return MultiFernet([Fernet(key.encode("ascii")) for key in keys])
    except (ValueError, UnicodeError) as exc:
        raise ImproperlyConfigured("Invalid integration encryption key") from exc

def _seal(text):
    return PREFIX + _cipher().encrypt(text.encode("utf-8")).decode("ascii")

def _open(value):
    if not isinstance(value, str) or not value.startswith(PREFIX):
        return value  # legacy values are rewritten by migration
    try:
        return _cipher().decrypt(value[len(PREFIX):].encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ImproperlyConfigured("Integration secret cannot be decrypted with configured keys") from exc

class EncryptedJSONField(models.JSONField):
    def from_db_value(self, value, expression, connection):
        value = super().from_db_value(value, expression, connection)
        if isinstance(value, str) and value.startswith(PREFIX):
            return json.loads(_open(value))
        return value

    def get_db_prep_save(self, value, connection):
        if hasattr(value, "resolve_expression"):
            raise ValueError("Integration credentials must be assigned as a dictionary")
        if value:
            if not isinstance(value, dict):
                raise ValueError("Integration credentials must be a dictionary")
            value = _seal(json.dumps(value, separators=(",", ":"), ensure_ascii=False))
        return super().get_db_prep_save(value, connection)

class EncryptedTextField(models.TextField):
    def from_db_value(self, value, expression, connection):
        return _open(value)

    def get_db_prep_save(self, value, connection):
        if hasattr(value, "resolve_expression"):
            raise ValueError("Integration secrets must be assigned as text")
        return super().get_db_prep_save(_seal(value) if value else value, connection)
