from tempfile import TemporaryDirectory
from pathlib import Path
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from apps.accounts.models import Profile

@override_settings(STORAGE_ACCEL_REDIRECT=False, ALLOWED_HOSTS=["testserver"])
class StorageGatewayTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.override = override_settings(MEDIA_ROOT=self.temp.name)
        self.override.enable()
        self.addCleanup(self.override.disable)
        User = get_user_model()
        self.owner = User.objects.create_user(email="doc-owner@example.test", password="test-pass-123")
        self.other = User.objects.create_user(email="doc-other@example.test", password="test-pass-123")
        self.name = "avatars/2026/12/private.png"
        self.path = Path(self.temp.name) / self.name
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"test-file")
        profile, _ = Profile.objects.get_or_create(user=self.owner)
        profile.avatar.name = self.name
        profile.save(update_fields=["avatar"])
        self.url = reverse("protected_media", kwargs={"name": self.name})

    def test_anonymous_and_other_user_denied(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_owner_download_private(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(b"".join(response.streaming_content), b"test-file")
        response.close()

    def test_unregistered_file_denied(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get("/media/unregistered.txt").status_code, 404)

    @override_settings(STORAGE_ACCEL_REDIRECT=True)
    def test_acceleration_only_after_authorization(self):
        self.client.force_login(self.other)
        self.assertNotIn("X-Accel-Redirect", self.client.get(self.url))
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response["X-Accel-Redirect"], "/media-internal/" + self.name)
