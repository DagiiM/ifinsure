# UI redesign evidence (ifinsta/ui-skill)

Scope: every Django template under `templates/` moved to the vendored ui-skill kit in `static/ui/`
(brand `forest`). Status words are PASS, FAIL or NOT VERIFIED. A person has not reviewed any screen.

| Check | Result | How |
|---|---|---|
| Every template compiles | PASS | `apps.core.test_ui_templates.TemplateCompileTests` |
| Parameterless pages render for customer, agent, staff, admin and anonymous | PASS | `ShellRenderTests` |
| Data-dependent pages (integrations, notifications, CRM) render and their forms save | PASS | `SeededPageTests`, plus a manual seeded render of CRM |
| No inline style, inline script, `on*` handler, `javascript:` URL or gradient in web templates | PASS | `apps.core.test_ui_source` |
| No gradients anywhere in shipped sources | PASS | `gradient_gate.py` |
| Kit design gate on 149 rendered pages | PASS for pages; 3 fragment partials (trash widget, search modal, notification dropdown) have no document head by design | `check.py --brownfield` on rendered HTML |
| Phone (390px) and desktop (1280px) overflow, light and dark | PASS for 8 sampled pages | `shots.py --fail-on-overflow` |
| Colour contrast of project additions | NOT VERIFIED | `check.py` found no token files in the project; the kit's own tokens are unmodified |
| Human-experience briefs | 9 briefs valid, 0 human-reviewed, 9 reviews pending | `human_check.py` |
| Screen-reader and keyboard walkthrough, real-device testing, user research | NOT VERIFIED | not performed |
| Emails in real mail clients, PDFs in the production renderer | NOT VERIFIED | not performed |

Emails and PDFs keep inline, solid-colour styles on purpose: mail clients and the PDF renderer ignore external CSS.
