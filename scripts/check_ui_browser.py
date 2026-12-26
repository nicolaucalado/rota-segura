"""Playwright browser check for the Rota Segura page and clean documentation screenshots.

Requires: uv run --with playwright python scripts/check_ui_browser.py [base_url]
On this machine the installed Chrome is used; on a machine with Playwright's
Chromium installed the executable_path argument can simply be removed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:9696").rstrip("/")
ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "images"
CHROME = os.environ.get("CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
LAUNCH = {"headless": True}
if Path(CHROME).exists():
    LAUNCH["executable_path"] = CHROME
SAVE = os.environ.get("ROTA_SCREENSHOTS", "1") == "1"
PREFIX = os.environ.get("ROTA_SCREENSHOT_PREFIX", "ui")


def shot(page, name: str, full: bool = False, sticky: bool = True) -> None:
    if not SAVE:
        return
    style = None
    if full and not sticky:
        style = page.add_style_tag(content=".site-header{position:static !important}")
    page.screenshot(path=str(IMAGES / f"{PREFIX}-{name}.png"), full_page=full)
    if style is not None:
        style.evaluate("node => node.remove()")


def main() -> int:
    IMAGES.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(**LAUNCH)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors: list[str] = []
        page.on("console", lambda m: errors.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
        page.goto(f"{BASE}/", wait_until="networkidle")
        page.wait_for_selector("#segments-body tr")
        initial_rows = page.locator("#segments-body tr").count()
        assert 1 <= initial_rows <= 10, "the collapsed priority table should show a short preview"
        print("PT title:", page.title())
        print("PT hero stat rows:", page.inner_text("#hero-stat-rows"), "| recall:", page.inner_text("#hero-stat-recall"))
        shot(page, "desktop-top")

        # Expand, filter and use a priority segment.
        page.click("#segments-toggle")
        assert page.locator("#segments-body tr").count() == 40, "expanded table should show all 40 segments"
        uf_options = page.locator("#segment-uf option").all_inner_texts()
        uf = uf_options[1]
        page.select_option("#segment-uf", uf)
        filtered_rows = page.locator("#segments-body tr").count()
        assert 1 <= filtered_rows < 40, "state filter should reduce the list"
        first_row_before = " | ".join(page.locator("#segments-body tr").first.inner_text().split("\n"))
        page.locator(".segment-use").first.click()
        page.wait_for_function("(uf) => document.querySelector('#field-uf').value === uf", arg=uf)
        assert page.locator(".example-chip[aria-pressed='true']").count() == 0
        print("filtered", uf, "rows:", filtered_rows, "|", first_row_before)
        assert "preenchidos" in page.inner_text("#form-status")
        page.select_option("#segment-uf", "all")

        # Default example -> result -> factors -> charts -> priority table.
        page.locator(".example-chip[data-example='dawn_single_rural']").click()
        page.click("#calculate-btn")
        page.wait_for_selector(".result-prob", timeout=20000)
        pt_result = (page.inner_text(".result-prob"), page.inner_text(".band-badge"), page.inner_text(".result-priority"))
        print("PT result:", pt_result)
        assert page.is_visible("#result-content .factor-item")
        shot(page, "desktop-simulator")
        page.locator("#prioridades").scroll_into_view_if_needed()
        shot(page, "desktop-priorities")

        # Example chips cover all four bands.
        for example_id in ("dawn_single_rural", "dawn_fog_single", "night_dual_urban", "day_dual_urban"):
            page.locator(f".example-chip[data-example='{example_id}']").click()
            page.click("#calculate-btn")
            page.wait_for_function("document.querySelector('.result-prob') !== null")
            page.wait_for_timeout(150)
            print("example", example_id, "->", page.inner_text(".result-prob"), "|", page.inner_text(".band-badge"))

        # Change the hour and let phase auto-fill, then calculate again.
        page.locator(".example-chip[data-example='dawn_single_rural']").click()
        page.select_option("#field-hora", "22")
        assert page.input_value("#field-fase_dia") == "Plena Noite", "hour 22 should suggest Plena Noite"
        page.click("#calculate-btn")
        page.wait_for_selector(".result-prob", timeout=20000)
        pt_after = page.inner_text(".result-prob")

        # English switch preserves the result and translates the page.
        page.click("#lang-en")
        page.wait_for_function("document.title.includes('Priority')")
        assert "Very high" in page.inner_text(".band-badge") or "High" in page.inner_text(".band-badge")
        assert page.inner_text(".result-prob") == pt_after.replace(",", "."), "language switch must keep the same result"
        print("EN title:", page.title())
        print("EN options:", page.locator("#field-uf option").first.inner_text(), "|", page.locator("#field-tipo_pista option").first.inner_text())
        print("EN segments header:", page.locator("#segments-table thead th").all_inner_texts())
        print("EN result:", page.inner_text(".result-prob"), "|", page.inner_text(".band-badge"))
        shot(page, "desktop-en")
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(200)
        shot(page, "full-en", full=True, sticky=False)

        page.click("#lang-pt")
        page.wait_for_function("document.querySelector('.site-nav a').textContent === 'Simulador'")
        assert "Muito alto" in page.inner_text(".band-badge") or "Alto" in page.inner_text(".band-badge")
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(200)
        shot(page, "full-pt", full=True, sticky=False)

        # Focus order on a fresh page: the skip link is the first Tab stop.
        fresh = browser.new_page(viewport={"width": 1440, "height": 1000})
        fresh.goto(f"{BASE}/", wait_until="networkidle")
        fresh.keyboard.press("Tab")
        first_focus = fresh.evaluate("document.activeElement.className")
        print("first tab focus class:", first_focus)
        assert "skip-link" in first_focus, "skip link should receive the first Tab"
        fresh.keyboard.press("Enter")
        fresh.wait_for_function("location.hash === '#conteudo'")
        assert fresh.evaluate("location.hash") == "#conteudo", "skip link should jump to the main content"
        fresh.close()

        # Mobile layout.
        mobile = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=1)
        m_errors: list[str] = []
        mobile.on("console", lambda m: m_errors.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
        mobile.on("pageerror", lambda exc: m_errors.append(f"pageerror: {exc}"))
        mobile.goto(f"{BASE}/", wait_until="networkidle")
        mobile.wait_for_selector("#segments-body tr")
        assert mobile.evaluate("document.documentElement.scrollWidth") <= 390, "mobile page should not overflow horizontally"
        shot(mobile, "mobile-top")
        mobile.locator(".example-chip[data-example='dawn_single_rural']").click()
        mobile.wait_for_selector(".result-prob", timeout=20000)
        mobile.locator("#analisar").scroll_into_view_if_needed()
        shot(mobile, "mobile-simulator")
        mobile.locator("#prioridades").scroll_into_view_if_needed()
        shot(mobile, "mobile-priorities")
        table = mobile.evaluate("(() => { const w = document.querySelector('.table-wrap'); return [w.scrollWidth, w.clientWidth]; })()")
        assert table[0] > table[1], "wide priority table should scroll inside its wrapper"
        print("mobile result:", mobile.inner_text(".result-prob"), "| table scroll:", table)

        assert not errors, errors
        assert not m_errors, m_errors
        browser.close()
    print("Browser checks passed with no console or page errors.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
