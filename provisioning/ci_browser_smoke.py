"""Run against disposable CI Compose deployment via Nginx."""
from pathlib import Path
from urllib.parse import urljoin
from playwright.sync_api import sync_playwright, expect
BASE = "http://127.0.0.1"
out = Path("ci-browser-evidence")
out.mkdir(exist_ok=True)
def login(page, email):
    page.goto(BASE + "/accounts/login/")
    page.get_by_label("Email", exact=True).fill(email)
    page.get_by_label("Password", exact=True).fill("ci-smoke-password-123")
    page.get_by_role("button", name="Sign In").click()
    page.wait_for_url(lambda url: "/accounts/login/" not in url)
with sync_playwright() as p:
    browser = p.chromium.launch()
    owner = browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
    page = owner.new_page()
    login(page, "smoke-owner@example.test")
    page.goto(BASE + "/documents/")
    expect(page.get_by_role("heading", name="Documents", exact=True)).to_be_visible()
    link = page.get_by_role("link", name="Download Synthetic policy certificate")
    expect(link).to_be_visible()
    path = link.get_attribute("href")
    file_url = urljoin(BASE, path)
    response = owner.request.get(file_url)
    assert response.status == 200, response.status
    assert response.body() == b"synthetic private document"
    assert "no-store" in response.headers.get("cache-control", "")
    assert "attachment" in response.headers.get("content-disposition", "")
    assert "x-accel-redirect" not in response.headers
    internal_url = file_url.replace("/media/", "/media-internal/", 1)
    assert owner.request.get(internal_url).status == 404
    page.screenshot(path=out / "documents-desktop.png", full_page=True)
    page.get_by_label("Search files").fill("does-not-match")
    page.get_by_role("button", name="Search", exact=True).click()
    expect(page.get_by_text("No documents match", exact=True)).to_be_visible()
    expect(page.get_by_role("status").filter(has_text="0 matching documents")).to_be_visible()
    expect(page.get_by_role("link", name="Download Synthetic policy certificate")).to_have_count(0)
    page.goto(BASE + "/billing/1/pay/")
    expect(page.get_by_text("Online payments are unavailable", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="Open secure checkout")).to_have_count(0)
    page.screenshot(path=out / "checkout-desktop.png", full_page=True)
    page.goto(BASE + "/wallet/deposit/")
    expect(page.get_by_role("heading", name="Wallet funding unavailable")).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(BASE + "/documents/")
    expect(page.get_by_role("heading", name="Documents", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    # The ui-skill shell uses a scrollable, always-visible mobile navigation rail.
    nav = page.get_by_role("navigation", name="Main", exact=True)
    expect(nav).to_be_visible()
    documents = nav.get_by_role("link", name="Documents", exact=True)
    expect(documents).to_have_attribute("aria-current", "page")
    documents.focus()
    expect(documents).to_be_focused()
    page.screenshot(path=out / "documents-mobile.png", full_page=True)
    anonymous = browser.new_context()
    assert anonymous.request.get(file_url).status == 404
    other = browser.new_context(viewport={"width": 1280, "height": 900})
    other_page = other.new_page()
    login(other_page, "smoke-other@example.test")
    other_page.goto(BASE + "/documents/")
    expect(other_page.get_by_text("No documents yet", exact=False)).to_be_visible()
    assert other.request.get(file_url).status == 404
    assert other.request.get(BASE + "/billing/1/pay/").status == 404
    browser.close()
print("Browser and Nginx authorization smoke checks passed.")
