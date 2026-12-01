"""Regression coverage for preserving object-level queryset scope."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group
from django.test import TestCase

from apps.core.services.visibility_service import VisibilityService
from apps.integrations.models import IntegrationCategory


class VisibilityScopeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(email="scope@example.test", password="test-pass-123")
        cls.other = User.objects.create_user(email="other@example.test", password="test-pass-123")
        cls.admin = User.objects.create_superuser(email="scope-admin@example.test", password="test-pass-123")
        cls.first = IntegrationCategory.objects.create(name="scope-first", slug="scope-first", visibility="private", owner=cls.user)
        cls.second = IntegrationCategory.objects.create(name="scope-second", slug="scope-second", visibility="private", owner=cls.user)
        cls.hidden = IntegrationCategory.objects.create(name="scope-hidden", slug="scope-hidden", visibility="private", owner=cls.other)
        cls.public = IntegrationCategory.objects.create(name="scope-public", slug="scope-public", visibility="public", is_published=True)
        cls.group = Group.objects.create(name="scope-group")
        cls.user.groups.add(cls.group)
        cls.restricted = IntegrationCategory.objects.create(name="scope-restricted", slug="scope-restricted", visibility="restricted")
        cls.restricted.allowed_groups.add(cls.group)

    def test_existing_scope_is_not_expanded(self):
        scoped = IntegrationCategory.objects.filter(pk__in=[self.first.pk, self.hidden.pk])
        self.assertQuerySetEqual(VisibilityService(self.user).filter_visible(scoped), [self.first])

    def test_empty_scope_remains_empty(self):
        scoped = IntegrationCategory.objects.none()
        self.assertFalse(VisibilityService(self.user).filter_visible(scoped).exists())

    def test_superuser_does_not_expand_scope(self):
        scoped = IntegrationCategory.objects.filter(pk=self.hidden.pk)
        self.assertQuerySetEqual(VisibilityService(self.admin).filter_visible(scoped), [self.hidden])

    def test_anonymous_scope_is_not_expanded(self):
        scoped = IntegrationCategory.objects.filter(pk=self.hidden.pk)
        self.assertFalse(VisibilityService(AnonymousUser()).filter_visible(scoped).exists())
        scoped = IntegrationCategory.objects.filter(pk=self.public.pk)
        self.assertQuerySetEqual(VisibilityService(AnonymousUser()).filter_visible(scoped), [self.public])

    def test_group_permissions_do_not_expand_scope(self):
        scoped = IntegrationCategory.objects.filter(pk=self.restricted.pk)
        self.assertQuerySetEqual(VisibilityService(self.user).filter_visible(scoped), [self.restricted])
        self.assertFalse(VisibilityService(self.other).filter_visible(scoped).exists())

    def test_order_and_projection_preserved(self):
        scoped = IntegrationCategory.objects.filter(pk__in=[self.first.pk, self.second.pk]).order_by("-name").values_list("pk", flat=True)
        self.assertEqual(list(VisibilityService(self.user).filter_visible(scoped)), [self.second.pk, self.first.pk])

    def test_trashed_records_stay_excluded(self):
        self.first.trash(user=self.user)
        scoped = IntegrationCategory.all_objects.filter(pk=self.first.pk)
        self.assertFalse(VisibilityService(self.user).filter_visible(scoped).exists())
