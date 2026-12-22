#!/usr/bin/env python3
"""Browser contract for the committed Go/WASM contact runtime."""

from __future__ import annotations

import functools
import hashlib
import http.server
import json
import os
import shutil
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "_site"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, _format: str, *_args: object) -> None:
        return


def browser_executable() -> str | None:
    candidates = (
        os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        shutil.which("google-chrome"),
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    )
    return next((candidate for candidate in candidates if candidate and Path(candidate).is_file()), None)


def isolated_browser(function):
    """Keep sync Playwright greenlets out of the concurrent suite's worker threads."""
    @functools.wraps(function)
    def invoke(*args, **kwargs):
        if threading.current_thread() is threading.main_thread():
            return function(*args, **kwargs)
        subprocess.run(
            [sys.executable, "-c",
             "import json, runpy, sys; path, name, data = sys.argv[1:]; "
             "args, kwargs = json.loads(data); runpy.run_path(path)[name](*args, **kwargs)",
             str(Path(__file__).resolve()), function.__name__, json.dumps([args, kwargs])],
            check=True, timeout=90,
        )
    return invoke


@isolated_browser
def test_root_favicon() -> None:
    handler = functools.partial(QuietHandler, directory=SITE)
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            executable = browser_executable()
            browser = playwright.chromium.launch(executable_path=executable) if executable else playwright.chromium.launch()
            page = browser.new_page()
            origin = f"http://127.0.0.1:{server.server_address[1]}"
            # Only the loopback artifact is reachable; no analytics or forms leave this test.
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
            page.goto(origin + "/")
            response = page.request.get(origin + "/favicon.ico")
            assert response.status == 200
            assert response.headers["content-type"] == "image/vnd.microsoft.icon"
            assert response.body() == (ROOT / "site/favicon.ico").read_bytes()
            # Playwright automatically aborts exact /favicon.ico requests while
            # routing is enabled. A query bypasses that harness special case.
            assert page.evaluate("""async () => {
                const image = new Image();
                image.src = '/favicon.ico?browser-contract';
                await image.decode();
                return [image.naturalWidth, image.naturalHeight];
            }""") == [48, 48]
            assert page.locator('link[rel="icon"]').get_attribute("href") == "assets/favicon.svg"
            assert page.locator('link[rel="icon"]').evaluate("link => link.href") == origin + "/assets/favicon.svg"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@isolated_browser
def test_wasm_submission_contract(expire_first_proof: bool = False, locale: str = "", clock_skew: int = 0, reject_all: bool = False, fallback: bool = False, screen_repair: bool = False) -> None:
    handler = functools.partial(QuietHandler, directory=SITE)
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    payload: dict[str, object] = {}
    wasm_requested = False
    wasm_request_suffix = "/contact-embed/contact-form.wasm?v=" + hashlib.sha256(
        (SITE / "contact-embed" / "contact-form.wasm").read_bytes()
    ).hexdigest()
    proof_requests = 0
    submit_requests = 0
    proof_received = 0.0
    proof_ages: list[float] = []

    try:
        with sync_playwright() as playwright:
            executable = browser_executable()
            browser = playwright.chromium.launch(executable_path=executable) if executable else playwright.chromium.launch()
            page = browser.new_page()
            page.add_init_script("window.events = []; window.gtag = (...args) => window.events.push(args);")
            origin = f"http://127.0.0.1:{server.server_address[1]}"
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
            # Contact fixtures must not send analytics to the live property.
            page.route("https://notomo.colinknapp.com/**", lambda route: route.abort())

            def observe_request(request) -> None:
                nonlocal wasm_requested
                if request.url.endswith(wasm_request_suffix):
                    wasm_requested = True

            def proof(route) -> None:
                nonlocal proof_requests, proof_received
                proof_requests += 1
                proof_received = time.monotonic()
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({
                        "challenge": f"graphics-wasm-browser-contract-{proof_requests}",
                        "difficulty": 0,
                        "ready_at": int(time.time() * 1000) + 2500,
                        "ready_in_ms": 2500,
                        "expires_at": 9_999_999_999_999,
                    }),
                )

            def submit(route) -> None:
                nonlocal submit_requests
                submit_requests += 1
                proof_ages.append(time.monotonic() - proof_received)
                if reject_all or (clock_skew and time.monotonic() - proof_received < 2.5) or (expire_first_proof and submit_requests == 1):
                    route.fulfill(status=403, content_type="application/json",
                                  body='{"code":"FORM_PROOF_INVALID","error":"Form verification expired or was invalid. Please try again."}')
                    return
                payload.update(route.request.post_data_json)
                route.fulfill(
                    status=202,
                    content_type="application/json",
                    body='{"ok":true,"success":true,"status":"queued"}',
                )

            if fallback:
                page.route("**/contact-form.wasm?*", lambda route: route.abort())
            page.on("request", observe_request)
            page.route("https://forms.motherboardrepair.ca/api/form-proof", proof)
            page.route("https://forms.motherboardrepair.ca/api/submit", submit)
            if clock_skew:
                page.add_init_script(f"const RealDate = Date; window.Date = class extends RealDate {{ constructor(...args) {{ super(...(args.length ? args : [RealDate.now() + {clock_skew} * 1000])); }} static now() {{ return RealDate.now() + {clock_skew} * 1000; }} }};")
            page.goto(f"http://127.0.0.1:{server.server_address[1]}/{locale}", wait_until="domcontentloaded")
            if fallback:
                assert page.evaluate("() => window.MRCContactReady.then(() => !window.MRCContactWASM)")
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                active = page.locator("html").evaluate(
                    "() => Boolean(window.MRCContactWASM && window.ContactForm === window.MRCContactWASM)"
                )
                if active or fallback:
                    break
                page.wait_for_timeout(50)
            else:
                raise AssertionError("Go/WASM contact runtime did not activate")
            page.locator('[name="name"]').fill("WASM Browser Contract")
            page.locator('[name="email"]').fill("production-acceptance@example.com")
            page.locator('[name="phone"]').fill("+1 226-555-0100")
            model = "Test RTX 3080" if screen_repair else "Test unlisted GPU"
            page.locator('[name="model"]').fill(model)
            page.locator('[name="gpu_family"]').select_option("rtx-3080" if screen_repair else "other")
            page.locator('[name="request_type"]').select_option("repair")
            if page.locator('[name="english_support_preference"]').count():
                page.locator('[name="english_support_preference"]').select_option("no")
            page.locator('[name="message"]').fill("Intercepted browser contract; no production lead is created.")
            page.locator('[name="service_type"]').select_option("In-Person")
            assert not page.locator('[name="rush_service"]').is_checked()
            page.locator('[name="rush_service"]').check()
            page.locator('[name="accept_terms"]').check()
            if screen_repair:
                decline = page.locator("#repair-decline")
                assert "C$1000" in decline.inner_text()
                assert decline.is_visible()
                page.locator('#repair-form button[type="submit"]').click()
                assert page.evaluate("document.activeElement.id") == "repair-decline"
                assert submit_requests == proof_requests == 0
                page.locator('[name="gpu_family"]').select_option("rtx-4070")
                assert decline.is_hidden()
                page.locator('[name="gpu_family"]').select_option("rtx-3080")
                assert decline.is_visible()
                page.locator('[name="request_type"]').select_option("verification")
                assert decline.is_hidden()
                assert page.locator('[name="model"]').input_value() == model
                assert page.locator('[name="message"]').input_value() == "Intercepted browser contract; no production lead is created."
                assert page.locator('[name="rush_service"]').is_checked()
            page.locator('#repair-form button[type="submit"]').click()
            if reject_all:
                page.locator("#form-status.error").wait_for(state="visible", timeout=15000)
                assert page.evaluate("window.events") == []
                assert page.locator('[name="message"]').input_value() == "Intercepted browser contract; no production lead is created."
                assert page.locator("#form-status").inner_text() == page.locator("#repair-form").get_attribute("data-error")
                assert page.locator('[name="rush_service"]').is_checked()
                assert page.locator('#repair-form button[type="submit"]').is_enabled()
                assert submit_requests == proof_requests == 2
                browser.close()
                return
            try:
                page.locator("#form-status.success").wait_for(state="visible", timeout=15000)
                assert page.evaluate("window.events") == [["event", "generate_lead", {"event_category": "contact_form"}]]
            except Exception as error:
                raise AssertionError(f"{locale=} {clock_skew=} {fallback=} {proof_requests=} {submit_requests=} {proof_ages=} status={page.locator('#form-status').inner_text()}") from error
            assert not page.locator('[name="rush_service"]').is_checked()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert submit_requests == (2 if expire_first_proof else 1)
    assert proof_requests == (2 if expire_first_proof else 1)
    assert wasm_requested
    assert payload["form_proof_token"] == f"graphics-wasm-browser-contract-{proof_requests}"
    assert payload["form_id"] == "graphics_card_repair_quote"
    assert payload["extra_fields"]["graphics_card_model"] == ("Test RTX 3080" if screen_repair else "Test unlisted GPU")
    assert payload["extra_fields"]["gpu_family"] == ("rtx-3080" if screen_repair else "other")
    assert payload["extra_fields"]["gpu_family_band"] == ("decline" if screen_repair else "review")
    assert payload["extra_fields"]["request_type"] == ("verification" if screen_repair else "repair")
    assert payload["extra_fields"]["rush_service"] is True
    assert payload["extra_fields"]["rush_fee"] == 130
    assert "form_proof_token" in payload
    assert "form_proof_counter" in payload


@isolated_browser
def test_notomo_link_csp() -> None:
    """The browser admits only the two owned carry endpoints, including tokens."""
    handler = functools.partial(QuietHandler, directory=SITE)
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = "https://notomo.colinknapp.com"
    allowed = [origin + "/n-link/" + site for site in ("graphicsrepair.ca", "graphicsrepair.com")]
    denied = [origin + "/n-link/unknown", origin + "/n-link/graphicsrepair.ca-extra",
              origin + "/unapproved", "https://unapproved.example/n-link/graphicsrepair.ca"]
    try:
        with sync_playwright() as playwright:
            executable = browser_executable()
            browser = playwright.chromium.launch(executable_path=executable) if executable else playwright.chromium.launch()
            for mobile in (False, True):
                context = browser.new_context(viewport={"width": 390 if mobile else 1440, "height": 844}, is_mobile=mobile)

                def fixture(route) -> None:
                    if route.request.url.startswith(f"http://127.0.0.1:{server.server_address[1]}/"):
                        route.continue_()
                    else:
                        # Every external request is a fixture; no telemetry or forms leave this test.
                        route.fulfill(status=200, body="{}", headers={"Access-Control-Allow-Origin": "*"})

                context.route("**/*", fixture)
                page = context.new_page()
                page.add_init_script("window.__csp = []; document.addEventListener('securitypolicyviolation', e => window.__csp.push({directive:e.effectiveDirective, blockedURI:e.blockedURI}));")
                for path in ("/", "/fr/", "/es/", "/vi/", "/ar/", "/ja/", "/privacy/", "/terms/", "/404.html"):
                    page.goto(f"http://127.0.0.1:{server.server_address[1]}{path}", wait_until="load")
                    results = page.evaluate("""async urls => {
                        const results = [];
                        for (const url of urls.allowed) {
                            for (const method of ['GET', 'POST']) {
                                try { const response = await fetch(url + '?token=fixture', {method}); results.push(response.ok); }
                                catch { results.push(false); }
                            }
                        }
                        for (const url of urls.denied) {
                            try { await fetch(url); results.push(true); }
                            catch { results.push(false); }
                        }
                        return results;
                    }""", {"allowed": allowed, "denied": denied})
                    assert results == [True] * 4 + [False] * 4, (path, mobile, results)
                    page.wait_for_timeout(50)
                    blocked = {event["blockedURI"] for event in page.evaluate("window.__csp") if event["directive"] == "connect-src"}
                    assert set(denied) <= blocked, (path, mobile, blocked)
                    assert not set(allowed) & blocked, (path, mobile, blocked)
                context.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    test_root_favicon()
    print("✓ Root ICO serves exact image bytes and decodes in Chromium; SVG link is unchanged")
    test_wasm_submission_contract(screen_repair=True)
    print("✓ Declined repair makes zero proof or submit requests; switching to Certification retains input and uses the committed Go/WASM runtime")
    test_wasm_submission_contract(expire_first_proof=True)
    print("✓ Expired proof refreshes and retries once using intercepted fixtures")
    for locale in ("fr/", "es/", "vi/", "ar/", "ja/"):
        test_wasm_submission_contract(expire_first_proof=True, locale=locale, clock_skew=600)
    test_wasm_submission_contract(locale="fr/", reject_all=True)
    for locale in ("", "fr/", "es/", "vi/", "ar/", "ja/"):
        test_wasm_submission_contract(expire_first_proof=True, locale=locale, clock_skew=600, fallback=True)
    test_wasm_submission_contract(locale="fr/", reject_all=True, fallback=True)
    print("✓ All locales retry with a fast clock; terminal French error retains input")
    test_notomo_link_csp()
    print("✓ Desktop/mobile CSP admits owned Notomo carry endpoints and blocks unapproved paths/origins")
