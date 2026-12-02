#!/usr/bin/env python3
"""Regenerate the README screenshots in docs/images/.

Seeds a throw-away test database with fictional records, renders pages through
Django's test client, and photographs them with the ui-skill kit's shots.py
(needs Chrome or Chromium). Nothing here touches a real database.

    DJANGO_SETTINGS_MODULE=config.settings.ci \
      python tools/ui_screenshots.py --shots /path/to/ui-skill/skills/ui/scripts/shots.py
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.ci")

PAGES = {
    # name: (url builder key)
    "crm": "/crm/",
    "customers": "/crm/customers/",
    "provider": "provider",
    "integration": "config",
    "logs": "/integrations/logs/",
    "wallet": "/wallet/",
    "notifications": "/notifications/",
}


def seed_and_render(out: Path) -> None:
    import django

    django.setup()
    from django.conf import settings
    from django.test import Client
    from django.test.utils import get_runner, setup_test_environment
    from django.utils import timezone
    from decimal import Decimal

    setup_test_environment()
    runner = get_runner(settings)(verbosity=0, interactive=False)
    old = runner.setup_databases()
    try:
        from apps.accounts.models.user import User
        from apps.crm.models.crm import (
            Customer, InsuranceProduct, InsuranceProvider, Lead, ProductBenefit, ProductCategory,
            ProviderContact,
        )
        from apps.integrations.models.integration import (
            IntegrationCategory, IntegrationConfig, IntegrationLog, IntegrationProvider,
        )
        from apps.notifications.models import Notification

        admin = User.objects.create_user(
            email="ada@example.invalid", password="pass-12345-Xyz", first_name="Ada",
            last_name="Admin", user_type="admin", is_superuser=True, is_staff=True,
        )
        cat = ProductCategory.objects.create(name="Motor", code="MTR")
        prov = InsuranceProvider.objects.create(
            name="Example Assurance", code="EXA", default_commission_rate=Decimal("10"),
            phone="0700 000 000", email="hello@example.invalid", website="https://example.invalid",
            address="1 Example Road", city="Nairobi", api_enabled=True, is_active=True,
        )
        ProviderContact.objects.create(
            provider=prov, name="Pat Example", title="Account manager", phone="0711 000 000",
            email="pat@example.invalid", is_primary=True,
        )
        prod = InsuranceProduct.objects.create(
            provider=prov, category=cat, name="Motor Cover", code="MC1", base_premium=Decimal("5000"),
            premium_type="fixed", short_description="Third-party and theft cover",
            description="Example product.", exclusions="Racing", featured=True,
            commission_rate=Decimal("8"),
        )
        InsuranceProduct.objects.create(
            provider=prov, category=cat, name="Motor Plus", code="MC2", base_premium=Decimal("3"),
            premium_type="percentage",
        )
        ProductBenefit.objects.create(
            product=prod, name="Theft", coverage_description="Up to KES 1,000,000",
            is_included=True, is_optional=True,
        )
        for first, last, stage in (("Jo", "Doe", "customer"), ("Amina", "Example", "prospect"),
                                   ("Sam", "Sample", "lead")):
            Customer.objects.create(
                customer_type="individual", first_name=first, last_name=last, phone="0722 000 000",
                email=f"{first.lower()}@example.invalid", lifecycle_stage=stage, assigned_agent=admin,
            )
        for name, status in (("Lee Lead", "new"), ("Kim Sample", "contacted")):
            Lead.objects.create(
                name=name, phone="0733 000 000", email="lead@example.invalid", status=status,
                follow_up_date=timezone.now().date(), assigned_to=admin, interest_category=cat,
            )
        icat = IntegrationCategory.objects.create(name="payment", slug="payment", description="Payments")
        iprov = IntegrationProvider.objects.create(
            category=icat, name="Example Pay", slug="examplepay", description="Sandbox provider",
            supports_webhooks=True, countries=["KE"],
            config_schema={"api_key": {"label": "API key", "type": "password", "required": True}},
        )
        cfg = IntegrationConfig.objects.create(
            provider=iprov, name="Sandbox payments", is_enabled=True, environment="sandbox",
            last_test_status="success", last_tested_at=timezone.now(),
        )
        for action, status in (("charge", "success"), ("charge", "failed"), ("refund", "success")):
            IntegrationLog.objects.create(
                config=cfg, action=action, status=status, response_time_ms=120,
                error_message="Timed out" if status == "failed" else "", reference_id=f"R-{action}-{status}",
            )
        Notification.objects.create(
            recipient=admin, title="Claim needs review", message="A claim is waiting for an agent.",
            notification_type="info", action_url="",
        )

        client = Client()
        client.force_login(admin)
        urls = dict(PAGES)
        urls["provider"] = f"/crm/providers/{prov.pk}/"
        urls["integration"] = f"/integrations/config/{cfg.pk}/"
        for name, url in urls.items():
            resp = client.get(url)
            if resp.status_code != 200:
                raise SystemExit(f"{url} returned {resp.status_code}")
            (out / f"{name}.html").write_bytes(resp.content)
    finally:
        runner.teardown_databases(old)


# Files kept in docs/images/ (page, theme, width). Everything else shot is discarded.
KEEP = [
    ("crm", "light", 1280), ("crm", "dark", 1280),
    ("integration", "light", 1280), ("integration", "dark", 1280),
    ("logs", "light", 1280), ("wallet", "dark", 1280),
    ("crm", "light", 390),
]


def keep_and_crop(raw: Path, out_dir: Path) -> None:
    """Keep the chosen shots under short names; crop phone shots to the first 800 css px."""
    try:
        from PIL import Image
    except ImportError:
        Image = None
    for page, theme, width in KEEP:
        src = raw / f"{page}--{theme}-forest--{width}.png"
        dst = out_dir / f"ui-{page}-{theme}{'-phone' if width == 390 else ''}.png"
        if Image and width == 390:
            img = Image.open(src)
            img.crop((0, 0, img.width, min(img.height, 1600))).save(dst, optimize=True)
        else:
            shutil.copy(src, dst)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--shots", required=True, help="path to ui-skill's shots.py")
    ap.add_argument("--out", default=str(ROOT / "docs" / "images"))
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as raw_tmp:
        site = Path(tmp)
        (site / "static").symlink_to(ROOT / "static")
        seed_and_render(site)
        pages = [f"{n}.html" for n in PAGES]
        subprocess.run(
            [sys.executable, args.shots, "--root", str(site), "--pages", *pages,
             "--themes", "light", "dark", "--widths", "1280", "390", "--height", "800",
             "--brand", "forest", "--out", raw_tmp, "--fail-on-overflow"],
            check=True,
        )
        keep_and_crop(Path(raw_tmp), out_dir)
    print(f"Wrote screenshots to {out_dir}")


if __name__ == "__main__":
    main()
