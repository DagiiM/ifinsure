"""Source scan: web templates stay inside the ui-skill kit's strict CSP rules.

No inline style, no inline script, no on* handlers, no javascript: URLs and no gradients.
Emails and PDFs are exempt: mail clients and the PDF renderer ignore external CSS, so they
carry their own solid-colour styles.
"""
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

TEMPLATES = Path(settings.BASE_DIR) / "templates"
EXEMPT = ("emails", "pdf")

RULES = {
    "inline <style>": re.compile(r"<style\b", re.I),
    "inline style attribute": re.compile(r"\sstyle\s*=", re.I),
    "inline <script> body": re.compile(r"<script\b(?![^>]*\bsrc=)", re.I),
    "on* event handler": re.compile(r"\son[a-z]+\s*=\s*[\"']", re.I),
    "javascript: URL": re.compile(r"javascript:", re.I),
    "gradient": re.compile(r"gradient\s*\(", re.I),
}


def web_templates():
    for path in sorted(TEMPLATES.rglob("*.html")):
        rel = path.relative_to(TEMPLATES)
        if rel.parts[0] in EXEMPT:
            continue
        yield rel, path


class TemplateSourceTests(SimpleTestCase):
    def test_web_templates_have_no_inline_behaviour_or_gradients(self):
        problems = []
        for rel, path in web_templates():
            text = path.read_text(encoding="utf-8")
            for label, rule in RULES.items():
                for match in rule.finditer(text):
                    line = text.count("\n", 0, match.start()) + 1
                    problems.append(f"{rel}:{line}: {label}")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_emails_and_pdfs_use_no_gradients_or_scripts(self):
        problems = []
        for folder in EXEMPT:
            for path in sorted((TEMPLATES / folder).rglob("*.html")):
                text = path.read_text(encoding="utf-8")
                for label in ("gradient", "inline <script> body", "on* event handler", "javascript: URL"):
                    for match in RULES[label].finditer(text):
                        line = text.count("\n", 0, match.start()) + 1
                        problems.append(f"{folder}/{path.name}:{line}: {label}")
        self.assertEqual(problems, [], "\n".join(problems))
