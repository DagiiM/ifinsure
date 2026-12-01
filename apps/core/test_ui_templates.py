"""UI template gates: every template compiles and every parameterless page renders.

These do not judge the design. They prove the templates are valid Django and that
the shared shell (base, sidebar, header) renders for each role without raising.
"""
from pathlib import Path

from django.conf import settings
from django.template import engines
from django.test import TestCase
from django.urls import URLPattern, URLResolver, get_resolver

from apps.accounts.models.user import User

TEMPLATE_ROOT = Path(settings.BASE_DIR) / "templates"
OK_STATUS = {200, 301, 302, 303, 400, 401, 403, 404, 405}


def _walk(patterns, prefix=""):
    for p in patterns:
        if isinstance(p, URLResolver):
            yield from _walk(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            route = prefix + str(p.pattern)
            if "<" not in route and "(?" not in route and "^" not in route:
                yield "/" + route.lstrip("/")


class TemplateCompileTests(TestCase):
    def test_every_template_compiles(self):
        engine = engines["django"]
        failures = []
        for path in sorted(TEMPLATE_ROOT.rglob("*.html")):
            name = path.relative_to(TEMPLATE_ROOT).as_posix()
            try:
                engine.get_template(name)
            except Exception as exc:  # noqa: BLE001 - report every failure at once
                failures.append(f"{name}: {exc}")
        self.assertEqual(failures, [], "\n".join(failures))


class ShellRenderTests(TestCase):
    ROLES = ("customer", "agent", "staff", "admin")

    @classmethod
    def setUpTestData(cls):
        cls.users = {}
        for role in cls.ROLES:
            cls.users[role] = User.objects.create_user(
                email=f"{role}@example.invalid",
                password="pass-12345-Xyz",
                first_name=role.title(),
                last_name="Tester",
                user_type=role,
                **({"is_superuser": True, "is_staff": True} if role == "admin" else {}),
            )

    def test_parameterless_pages_render_for_each_role(self):
        routes = sorted(set(_walk(get_resolver().url_patterns)))
        skip = ("/admin/", "/static/", "/media/", "/logout", "/webhook", "/api/")
        routes = [r for r in routes if not any(s in r for s in skip)]
        self.assertGreater(len(routes), 20)
        bad = []
        for role, user in self.users.items():
            self.client.force_login(user)
            for route in routes:
                try:
                    resp = self.client.get(route)
                except Exception as exc:  # noqa: BLE001
                    bad.append(f"{role} GET {route}: {type(exc).__name__}: {exc}")
                    continue
                if resp.status_code not in OK_STATUS:
                    bad.append(f"{role} GET {route}: HTTP {resp.status_code}")
        self.assertEqual(bad, [], "\n".join(bad[:40]))

    def test_anonymous_pages_render(self):
        for route in ("/", "/accounts/login/"):
            resp = self.client.get(route)
            self.assertIn(resp.status_code, OK_STATUS, route)
