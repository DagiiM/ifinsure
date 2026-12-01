from cryptography.fernet import Fernet
from django.db import connection
from django.test import TestCase, override_settings
from apps.integrations.models import IntegrationCategory, IntegrationProvider, IntegrationConfig

@override_settings(INTEGRATION_ENCRYPTION_KEYS=[Fernet.generate_key().decode()])
class CredentialEncryptionTests(TestCase):
    def test_roundtrip_and_no_plaintext_at_rest(self):
        category = IntegrationCategory.objects.create(name="payment", slug="security-payment")
        provider = IntegrationProvider.objects.create(category=category, name="Test", slug="security-test", description="Test")
        obj = IntegrationConfig.objects.create(provider=provider, name="Sandbox", credentials={"token": "nonpublic-test-token"}, webhook_secret="nonpublic-test-secret")
        obj.refresh_from_db()
        self.assertEqual(obj.credentials, {"token": "nonpublic-test-token"})
        self.assertEqual(obj.webhook_secret, "nonpublic-test-secret")
        with connection.cursor() as cursor:
            cursor.execute("SELECT credentials, webhook_secret FROM integrations_integrationconfig WHERE id = %s", [obj.pk])
            row = cursor.fetchone()
        self.assertNotIn("nonpublic-test-token", str(row))
        self.assertNotIn("nonpublic-test-secret", str(row))
        self.assertIn("fernet:v1:", str(row))
