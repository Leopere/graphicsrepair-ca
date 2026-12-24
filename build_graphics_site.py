#!/usr/bin/env python3
"""Build the production-only Graphics Repair Canada static artifact."""

from __future__ import annotations

import argparse
import hashlib
import html
import importlib.util
import json
import shutil
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "site"
OUTPUT = ROOT / "_site"
DOMAIN = "https://graphicsrepair.ca"
META_FALLBACK = '<noscript><img height="1" width="1" hidden alt="" src="https://www.facebook.com/tr?id=1764271592154730&amp;ev=PageView&amp;noscript=1" /></noscript>'
POSTHOG_ORIGINS = "https://e.graphicsrepair.ca https://e.graphicsrepair.com https://e.gpufix.ca https://e.fixgpu.ca https://posthog.a250.ca"
NOTOMO_ORIGIN = "https://notomo.colinknapp.com"
NOTOMO_SITE_ID = "graphicsrepair.ca"
NOTOMO_COM_SITE_ID = "graphicsrepair.com"
NOTOMO_INTEGRITY = "sha384-2pTtsurqO/Z0ssY0NXuxa4nndtscVtnZenYFchX4OvKlCMS+qy6YRRLFtiC2+ISo sha384-J2Jisio8cU2th3GeXoIuITKiKU8sQb9BdA218XAh/snexm2oyQNqIQtZp8UwZXNL"
NOTOMO_CONFIG_SRC = (
    f"{NOTOMO_ORIGIN}/n-config/{NOTOMO_SITE_ID} {NOTOMO_ORIGIN}/n-config/{NOTOMO_COM_SITE_ID}"
)
NOTOMO_LINK_SRC = (
    f"{NOTOMO_ORIGIN}/n-link/{NOTOMO_SITE_ID} {NOTOMO_ORIGIN}/n-link/{NOTOMO_COM_SITE_ID}"
)
CONTACT_EMBED_SOURCE = SOURCE / "contact-embed"
CONTACT_FALLBACK_SOURCE = SOURCE / "js/contact-form.min.js"
LOCALE_ORDER = ("en", "fr", "es", "vi", "ar", "ja")
HREFLANG = {"en": "en-CA", "fr": "fr-CA", "es": "es-419", "vi": "vi-VN", "ar": "ar", "ja": "ja-JP"}
LEGAL_REVIEWED_DATE = "2026-11-17"
GPU_CERTIFICATION_FEE_CAD = 50
GPU_VALUE_TABLE = json.loads((SOURCE / "gpu-family-values.json").read_text(encoding="utf-8"))
FAVICON_SIZES = (16, 32, 48)


def generate_favicon() -> None:
    """Regenerate the committed ICO with librsvg2-bin and python3-pil."""
    import io
    import subprocess
    from PIL import Image

    frames = []
    for size in FAVICON_SIZES:
        rendered = subprocess.check_output([
            "rsvg-convert", "--width", str(size), "--height", str(size),
            str(ROOT / "docs/boot-logo.svg"),
        ])
        png = io.BytesIO()
        with Image.open(io.BytesIO(rendered)) as image:
            image.convert("RGBA").save(png, format="PNG", optimize=False, compress_level=9)
        frames.append(png.getvalue())
    offset = 6 + 16 * len(frames)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(frames)))
    for size, frame in zip(FAVICON_SIZES, frames):
        directory.extend(struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(frame), offset))
        offset += len(frame)
    (SOURCE / "favicon.ico").write_bytes(directory + b"".join(frames))

content_spec = importlib.util.spec_from_file_location("graphics_site_content", SOURCE / "content.py")
if content_spec is None or content_spec.loader is None:
    raise RuntimeError("Unable to load localized site content")
content_module = importlib.util.module_from_spec(content_spec)
content_spec.loader.exec_module(content_module)
LOCALES = content_module.LOCALES
FORM_COPY = content_module.FORM_COPY
UI_COPY = content_module.UI_COPY


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def gpu_value_policy(locale: str) -> dict[str, str]:
    copy = content_module.GPU_VALUE_COPY[locale]
    return {
        key: copy[key].format(
            threshold=f"C${GPU_VALUE_TABLE['repair_threshold_cad']}",
            certification=f"C${GPU_CERTIFICATION_FEE_CAD}",
        )
        for key in ("threshold", "certification", "simple_work", "decline_message")
    }


def render_gpu_family_guide(locale: str, choose: str) -> tuple[str, str]:
    copy = content_module.GPU_VALUE_COPY[locale]
    families_by_band = {band: [] for band in ("accept", "decline", "review")}
    options = [f'<option value="">{esc(choose)}</option>']
    for row in GPU_VALUE_TABLE["families"]:
        label = copy[row["label_key"]] if locale != "en" and "label_key" in row else row["family"]
        band = row["band"]
        options.append(f'<option value="{esc(row["id"])}" data-band="{esc(band)}">{esc(label)}</option>')
        families_by_band[band].append(label)
    options.append(f'<option value="other" data-band="review">{esc(copy["other"])}</option>')
    families_by_band["review"].append(copy["other"])
    separator = "、" if locale == "ja" else "، " if locale == "ar" else ", "
    bands = "".join(
        f'<li data-band="{band}"><strong>{esc(copy[band])}</strong> · {esc(separator.join(labels))}</li>'
        for band, labels in families_by_band.items()
    )
    month = content_module.GPU_VALUE_REVIEW_MONTHS[GPU_VALUE_TABLE["reviewed_on"][:7]][locale]
    reviewed = copy["reviewed"].format(month=month)
    guide = f'<div id="gpu-family-guide"><h3>{esc(copy["guide"])}</h3><ul>{bands}</ul><p>{esc(reviewed)}</p></div>'
    select = f'<label>{esc(copy["family"])}<select name="gpu_family" required>{"".join(options)}</select></label>'
    return guide, select


def notomo_script() -> str:
    return (
        f'<script async src="/assets/notomo-loader.js" '
        f'data-tracker-src="{NOTOMO_ORIGIN}/n.js" '
        f'data-tracker-integrity="{NOTOMO_INTEGRITY}"></script>'
    )


def contact_scripts() -> str:
    manifest = json.loads((CONTACT_EMBED_SOURCE / "manifest.json").read_text(encoding="utf-8"))
    key = manifest["loader_sha256"][:12]
    site_key = hashlib.sha256((SOURCE / "assets/site.js").read_bytes()).hexdigest()[:12]
    return f'<script src="/contact-embed/loader.js?v={key}" defer></script>\n  <script src="/assets/site.js?v={site_key}" defer></script>'


def locale_path(locale: str) -> str:
    return "" if locale == "en" else f"{locale}/"


def language_links(current: str) -> str:
    links = []
    for locale in LOCALE_ORDER:
        content = LOCALES[locale]
        active = ' aria-current="page"' if locale == current else ""
        links.append(
            f'<a href="/{locale_path(locale)}" lang="{esc(content["tag"])}" '
            f'data-language="{locale}"{active}>{esc(content["native"])}</a>'
        )
    return "".join(links)


def alternates(page: str = "") -> str:
    tags = []
    for locale in LOCALE_ORDER:
        url = f"{DOMAIN}/{locale_path(locale)}{page}"
        tags.append(f'<link rel="alternate" hreflang="{HREFLANG[locale]}" href="{url}">')
    tags.append(f'<link rel="alternate" hreflang="x-default" href="{DOMAIN}/{page}">')
    return "\n".join(tags)


def header(content: dict[str, object], locale: str, asset_prefix: str | None = None, anchor_prefix: str = "") -> str:
    prefix = ("" if locale == "en" else "../") if asset_prefix is None else asset_prefix
    ui = UI_COPY[locale]
    return f"""
    <a class="skip-link" href="#main">{esc(ui['skip'])}</a>
    <div class="network-bar"><div class="shell">{esc(content['network'])} <a href="https://motherboardrepair.ca/" rel="noopener">motherboardrepair.ca</a></div></div>
    <header class="site-header">
      <div class="shell header-row">
        <a class="brand" href="/{locale_path(locale)}">
          <img src="{prefix}assets/mrc-logo.svg" width="182" height="66" alt="MRC">
          <span><strong>Graphics Repair</strong><small>Canada</small></span>
        </a>
        <button class="menu-button" type="button" aria-expanded="false" aria-controls="site-nav">{esc(ui['menu'])}</button>
        <nav id="site-nav" aria-label="{esc(ui['primary'])}">
          <a href="{anchor_prefix}#faults">{esc(content['nav_faults'])}</a>
          <a href="{anchor_prefix}#process">{esc(content['nav_process'])}</a>
          <a href="{anchor_prefix}#gpu-certification">{esc(content['nav_check'])}</a>
          <a class="button button-small" href="{anchor_prefix}#contact">{esc(content['nav_contact'])}</a>
        </nav>
      </div>
    </header>"""


def footer(content: dict[str, object], locale: str, asset_prefix: str | None = None) -> str:
    prefix = ("" if locale == "en" else "../") if asset_prefix is None else asset_prefix
    ui = UI_COPY[locale]
    repair_href = f"/{locale_path(locale)}#contact"
    return f"""
    <footer class="site-footer">
      <div class="shell footer-grid">
        <div><img src="{prefix}assets/mrc-logo-white.svg" width="158" height="57" alt="MRC" loading="lazy" decoding="async"><p>{esc(content['copyright'])}</p></div>
        <div><p><a href="https://motherboardrepair.ca/" rel="noopener">{esc(content['backlink'])}</a></p><p><a href="/privacy/">{esc(content['privacy'])}</a> · <a href="/terms/">{esc(content['terms'])}</a></p></div>
        <nav class="languages" aria-label="{esc(ui['footer_languages'])}">{language_links(locale)}</nav>
      </div>
    </footer>
    <div class="repair-prompt" data-repair-prompt hidden>
      <a class="repair-prompt__open" href="{repair_href}" data-repair-open>{esc(content['nav_contact'])}</a>
      <button class="repair-prompt__dismiss" type="button" data-repair-dismiss aria-label="{esc(ui['dismiss_repair'])}">&times;</button>
    </div>"""


def render_index(locale: str) -> str:
    c = LOCALES[locale]
    f = FORM_COPY[locale]
    ui = UI_COPY[locale]
    policy = gpu_value_policy(locale)
    family_guide, family_select = render_gpu_family_guide(locale, f["choose"])
    path = locale_path(locale)
    prefix = "" if locale == "en" else "../"
    canonical = f"{DOMAIN}/{path}"
    list_items = lambda values: "".join(f"<li>{esc(value)}</li>" for value in values)
    fault_cards = "".join(
        f'<article class="fault-card"><span class="trace-dot" aria-hidden="true"></span><h3>{esc(c[f"fault{index}_title"])}</h3><p>{esc(c[f"fault{index}_body"])}</p></article>'
        for index in (1, 2, 3)
    )
    steps = "".join(
        f'<li><span>{esc(number)}</span><div><h3>{esc(title)}</h3><p>{esc(body)}</p></div></li>'
        for number, title, body in c["steps"]
    )
    country_options = "".join(
        f'<option value="{esc(code)}">{esc(name)}</option>'
        for code, name in f["country_options"]
    )
    reply_language_field = ""
    if locale != "en":
        reply_language_field = f'''
        <label>{esc(f['reply_language'])}<select name="english_support_preference" required aria-describedby="reply-language-hint"><option value="">{esc(f['choose'])}</option><option value="no">{esc(f['reply_page_language'])}</option><option value="yes">{esc(f['reply_english'])}</option></select><small id="reply-language-hint" class="form-hint">{esc(f['reply_language_hint'])}</small></label>'''
    schema = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Organization", "@id": f"{DOMAIN}/#organization",
                "name": "Graphics Repair Canada", "alternateName": "MRC",
                "url": f"{DOMAIN}/", "telephone": "+1-226-702-0555",
                "logo": f"{DOMAIN}/assets/mrc-logo.svg",
                "sameAs": ["https://motherboardrepair.ca/"],
            },
            {
                "@type": "Service", "@id": f"{canonical}#service",
                "name": c["title"], "description": c["description"],
                "provider": {"@id": f"{DOMAIN}/#organization"},
                "areaServed": {"@type": "Country", "name": "Canada"},
                "serviceType": "Board-level graphics card and GPU repair",
                "offers": {"@type": "Offer", "name": "GPU Certification", "price": str(GPU_CERTIFICATION_FEE_CAD), "priceCurrency": "CAD"},
            },
        ],
    }
    return f"""<!DOCTYPE html>
<html lang="{esc(c['tag'])}" dir="{esc(c['dir'])}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="{esc(c['description'])}">
  <meta name="robots" content="index,follow,max-image-preview:large">
  <meta name="referrer" content="strict-origin-when-cross-origin">
  <meta http-equiv="Content-Security-Policy" content="default-src 'self'; img-src 'self' data: {POSTHOG_ORIGINS} https://bzr.openai.com https://www.facebook.com https://alb.reddit.com https://www.redditstatic.com https://*.google-analytics.com https://*.googletagmanager.com; style-src 'self'; script-src 'self' 'wasm-unsafe-eval' {NOTOMO_ORIGIN}/n.js {NOTOMO_ORIGIN}/n-rrweb.js {POSTHOG_ORIGINS} https://bzrcdn.openai.com https://connect.facebook.net https://www.redditstatic.com https://www.googletagmanager.com; connect-src 'self' https://forms.motherboardrepair.ca {NOTOMO_ORIGIN}/collect {NOTOMO_ORIGIN}/replay {NOTOMO_CONFIG_SRC} {NOTOMO_LINK_SRC} {POSTHOG_ORIGINS} https://bzr.openai.com https://www.facebook.com https://connect.facebook.net https://alb.reddit.com https://www.redditstatic.com https://*.google-analytics.com https://*.analytics.google.com https://*.googletagmanager.com; object-src 'none'; base-uri 'self'; form-action 'none'; upgrade-insecure-requests">
  <title>{esc(c['title'])}</title>
  <link rel="canonical" href="{canonical}">
  {alternates()}
  <meta property="og:type" content="website"><meta property="og:site_name" content="Graphics Repair Canada"><meta property="og:title" content="{esc(c['title'])}"><meta property="og:description" content="{esc(c['description'])}"><meta property="og:url" content="{canonical}"><meta property="og:image" content="{DOMAIN}/assets/gpu-repair.webp">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="stylesheet" href="{prefix}assets/style.css">
  <link rel="icon" href="{prefix}assets/favicon.svg" type="image/svg+xml">
  <script type="application/ld+json">{json.dumps(schema, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')}</script>
  <script defer src="/assets/ga4.js"></script>{notomo_script()}
  {contact_scripts()}
</head>
<body data-locale="{locale}" data-default-country="{esc(c['country'])}">
  {META_FALLBACK}
{header(c, locale)}
<main id="main">
  <section class="hero">
    <div class="hero-art" aria-hidden="true"><img src="{prefix}assets/gpu-repair-720.webp" srcset="{prefix}assets/gpu-repair-480.webp 480w, {prefix}assets/gpu-repair-720.webp 720w" sizes="(max-width: 920px) 100vw, 51vw" width="720" height="720" alt="" fetchpriority="high" decoding="async"></div>
    <div class="shell hero-grid"><div class="hero-copy">
      <p class="eyebrow">{esc(c['eyebrow'])}</p><h1>{esc(c['hero'])}</h1><p class="lede">{esc(c['hero_body'])}</p>
      <p>{esc(policy['threshold'])} {esc(policy['certification'])}</p>
      <div class="hero-actions"><a class="button" href="#contact">{esc(c['hero_cta'])}</a><span>{esc(c['hero_note'])}</span></div>
    </div><div class="board-card" aria-hidden="true"><span>GPU</span><strong>TEST / REPAIR</strong><small>NVIDIA · AMD</small></div></div>
  </section>
  <div class="language-notice"><div class="shell"><span>{esc(c['notice'])}</span><nav class="languages" aria-label="{esc(ui['languages'])}">{language_links(locale)}</nav></div></div>
  <section class="section" id="faults"><div class="shell"><div class="section-heading"><p class="eyebrow">01 / {esc(c['nav_faults'])}</p><h2>{esc(c['faults_title'])}</h2><p>{esc(c['faults_intro'])}</p></div><div class="fault-grid">{fault_cards}</div></div></section>
  <section class="section section-dark"><div class="shell split"><div><p class="eyebrow">02 / {esc(c['scope_title'])}</p><h2>{esc(c['scope_title'])}</h2><p>{esc(c['scope_body'])}</p><p>{esc(policy['threshold'])}</p>{family_guide}<ul class="check-list">{list_items(c['scope_items'])}</ul></div><div class="limit-card"><h3>{esc(c['limits_title'])}</h3><ul>{list_items([policy['simple_work'], policy['certification'], *c['limits_items']])}</ul></div></div></section>
  <section class="section" id="process"><div class="shell"><div class="section-heading"><p class="eyebrow">03 / {esc(c['nav_process'])}</p><h2>{esc(c['process_title'])}</h2></div><ol class="steps">{steps}</ol></div></section>
  <section class="section verification" id="gpu-certification"><div class="shell split"><div><p class="eyebrow">04 / {esc(c['nav_check'])}</p><h2>{esc(c['check_title'])}</h2><p>{esc(c['check_body'])}</p><ul class="check-list">{list_items(c['check_items'])}</ul></div><div class="price-card"><span>{esc(c['check_price'])}</span><small>{esc(c['hero_note'])}</small><a class="button" href="#contact">{esc(c['nav_check'])}</a></div></div></section>
  <section class="section contact-section" id="contact"><div class="shell contact-grid"><div><p class="eyebrow">05 / {esc(c['nav_contact'])}</p><h2>{esc(c['contact_title'])}</h2><p>{esc(c['contact_intro'])}</p><p>{esc(policy['threshold'])} {esc(policy['simple_work'])} {esc(policy['certification'])}</p><div class="reply-card"><h3>{esc(c['reply_title'])}</h3><p>{esc(c['reply_body'])}</p></div></div>
    <form id="repair-form" class="repair-form" novalidate data-sending="{esc(c['sending'])}" data-success="{esc(c['success'])}" data-error="{esc(c['error'])}">
      <input type="hidden" name="form_id" value="graphics_card_repair_quote"><input type="hidden" name="start_time" value="">
      <fieldset><legend>{esc(f['contact_details'])}</legend>
        <div class="form-row"><label>{esc(c['name'])}<input name="name" type="text" autocomplete="name" maxlength="100" required></label><label>{esc(c['email'])}<input name="email" type="email" autocomplete="email" maxlength="254" aria-describedby="email-hint" required><small id="email-hint" class="form-hint">{esc(f['email_hint'])}</small></label></div>
        <label>{esc(c['phone'])}<input name="phone" id="phone" type="tel" autocomplete="tel" inputmode="tel" maxlength="30" aria-describedby="phone-validation-profile phone-hint" data-error="{esc(f['phone_error'])}" required><span id="phone-validation-profile" class="phone-detection" data-international-label="{esc(f['international_phone'])}" aria-live="polite"></span><small id="phone-hint" class="form-hint">{esc(f['phone_hint'])}</small></label>{reply_language_field}
      </fieldset>
      <fieldset><legend>{esc(f['card_details'])}</legend>
        {family_select}
        <label>{esc(c['model'])}<input name="model" type="text" maxlength="160" required aria-describedby="model-hint"><small id="model-hint" class="form-hint">{esc(f['model_hint'])}</small></label>
      </fieldset>
      <fieldset><legend>{esc(f['request_details'])}</legend>
        <label>{esc(c['service'])}<select name="request_type" required><option value="">{esc(f['choose'])}</option><option value="repair">{esc(c['repair'])}</option><option value="verification">{esc(c['verify'])}</option></select></label>
        <p id="repair-decline" role="status" tabindex="-1" hidden>{esc(policy['decline_message'])}</p>
        <label>{esc(f['request_prompt'])}<textarea name="message" rows="6" minlength="20" maxlength="900" required aria-describedby="request-hint"></textarea><small id="request-hint" class="form-hint">{esc(f['request_hint'])}</small></label>
      </fieldset>
      <fieldset><legend>{esc(f['intake'])}</legend>
        <label>{esc(f['intake'])}<select name="service_type" id="service_type" required aria-describedby="intake-hint"><option value="">{esc(f['choose'])}</option><option value="In-Person">{esc(f['dropoff'])}</option><option value="Mail-In">{esc(f['mailin'])}</option></select><small id="intake-hint" class="form-hint">{esc(f['intake_hint'])}</small></label>
        <label class="consent"><input name="rush_service" type="checkbox" value="yes"><span>{esc(f['rush_service'])}</span></label>
        <div id="mailing-fields" class="conditional-fields" hidden>
          <label>{esc(f['return_country'])}<select name="return_country" id="return_country" autocomplete="country-name" aria-describedby="country-hint" disabled><option value="">{esc(f['select_country'])}</option>{country_options}</select><small id="country-hint" class="form-hint">{esc(f['country_hint'])}</small></label>
          <label>{esc(f['province_region'])}<input name="province" type="text" maxlength="100" autocomplete="address-level1" disabled></label>
          <label>{esc(f['address'])}<textarea name="mailing_address" rows="3" maxlength="300" autocomplete="street-address" aria-describedby="address-hint" disabled></textarea><small id="address-hint" class="form-hint">{esc(f['address_hint'])}</small></label>
          <label>{esc(f['unit'])}<input name="unit_number" type="text" maxlength="30" autocomplete="address-line2" disabled></label>
          <div id="international-mailing-fields" class="conditional-fields conditional-fields-nested" role="group" aria-labelledby="international-title" hidden>
            <div><strong id="international-title">{esc(f['international_title'])}</strong><p class="form-hint">{esc(f['international_hint'])}</p></div>
            <label class="consent"><input name="ownership_confirmed" type="checkbox" value="confirmed" disabled><span>{esc(f['ownership_confirmed'])}</span></label>
            <label class="consent"><input name="international_shipping_ack" type="checkbox" value="accepted" disabled><span>{esc(f['international_shipping_ack'])}</span></label>
          </div>
        </div>
      </fieldset>
      <div class="auxiliary-field" inert><label>Website<input name="website" type="text" tabindex="-1" autocomplete="off"></label></div>
      <label class="consent"><input name="accept_terms" type="checkbox" required><span>{esc(c['consent'])} <a href="/privacy/" target="_blank" rel="noopener">{esc(c['privacy'])}</a> {esc(f['consent_joiner'])} <a href="/terms/" target="_blank" rel="noopener">{esc(c['terms'])}</a>.</span></label>
      <button class="button" type="submit">{esc(c['send'])}</button><p id="form-status" class="form-status" role="status" aria-live="polite"></p>
    </form>
  </div></section>
</main>
{footer(c, locale)}
</body></html>"""


def render_legal(kind: str) -> str:
    if kind == "privacy":
        title = "Privacy Policy"
        description = "Our privacy policy explains how we use your contact details. It also covers what this site records while you visit."
        body = """
        <h2>Information we collect</h2><p>When you submit the repair form, we receive the name, email, phone number and the phone format used to validate it, GPU family and its repair eligibility category, card manufacturer and model, request type, symptoms, repair history and optional rush service request you provide. For a mail-in request, we also receive the return country, province, state or region, return address and optional unit number you provide. For an international mail-in request, we receive your ownership or owner-authorization confirmation and your acknowledgement of cross-border shipping costs and instructions. We use this information to review your request, contact you and carry out the work if we agree to take the job. We do not ask for the card serial number.</p>
        <h2>Form processing</h2><p>The form is sent to MRC's form service at forms.motherboardrepair.ca. Along with the fields shown, it sends your drop-off or mail-in choice, phone validation profile (the format used to check your number), international-mail-in status, page language, selected text-message reply language, consent confirmation and source site. Do not include passwords, payment-card numbers or unrelated sensitive information.</p>
        <h2>Language preference</h2><p>If you choose a language, the site stores that language code in your browser's local storage so it can open the same translation on a later visit. It is not sent with analytics.</p>
        <h2>Website analytics and session replay</h2><p>We use Google Analytics 4 and self-hosted PostHog to measure site usage. The Reddit and Meta pixels report page visits to Reddit and Meta respectively to measure advertising performance.</p><p>We use our self-hosted Notomo service to understand page visits, navigation, visit duration, browser errors and how people use the site. Notomo stores random visitor and session identifiers in local and session storage. It receives the page path without query or fragment details, the referring path, page title, campaign tags, screen and viewport size, visit duration and technical error details. Notomo also records page contents and your interactions as a session replay. This recording includes literal text entered into website fields as you type, including repair-form fields before you submit the form. Do not enter passwords, payment-card numbers or unrelated sensitive information. We do not use fingerprinting.</p>
        <h2>Website operation</h2><p>GitHub Pages delivers the site and may temporarily process IP addresses, browser details, requested paths and timestamps in ordinary hosting logs. Cloudflare provides authoritative DNS for this site and processes requests sent to the separate form service.</p>
        <h2>Privacy questions</h2><p>Use the contact form to ask MRC a privacy question. Do not send unrelated sensitive information through the form.</p>
        """
    else:
        title = "Service Terms"
        description = "These service terms explain how repair requests work. Read about quotes, rush service and shipping before you send your device."
        policy = gpu_value_policy("en")
        body = f"""
        <h2>Sending a request</h2><p>Graphics Repair Canada is an MRC specialist site. Submitting the form sends a request for review; it does not reserve a time, authorize work or guarantee a repair. Canada is our main market. International mail-in service is available only for jobs MRC accepts. Do not mail a card until MRC provides shipping instructions.</p>
        <h2>Repair eligibility</h2><p>{esc(policy['threshold'])} {esc(policy['simple_work'])} If your GPU family is unlisted, you can send a request for review. {esc(policy['certification'])}</p>
        <h2>International mail-in</h2><p>Before shipping from outside Canada, wait for MRC’s instructions about the customs broker, carrier and return costs for your request. The customer is responsible for shipping, customs, duties, taxes, brokerage, insurance and return costs. Service availability and permitted shipping routes depend on the origin country, card and carrier restrictions.</p>
        <h2>GPU Certification</h2><p>The ${GPU_CERTIFICATION_FEE_CAD} CAD plus tax price covers a check of one used graphics card that MRC has agreed to take. We compare it with its sales listing and the parts expected for that model. We record its identifying details, model, memory, chips, circuit board, cooler and other required parts. This can reveal missing, substituted or changed chips and other differences found in deceptive sales of used cards.</p><p>We also try to boot the card in our shop’s test system. If it boots, you receive a written test report listing the checks we completed and the results we observed. GPU Certification reports only what we observe on that card. It does not certify that the card meets the manufacturer’s standards and is not a repair diagnostic, authenticity or performance guarantee, warranty, or assurance that there are no hidden faults. We do not establish the seller’s intent or ownership of the card, or make legal findings of fraud.</p><p>Shipping, repair and parts cost extra. The certification fee is non-refundable once checking begins.</p>
        <h2>Reviewing your request and quoting repairs</h2><p>We review your request for free to decide whether we can take the job. This review is not a repair diagnostic. Once a card we have agreed to work on arrives, we diagnose it and give you a quote. No repair work begins until you approve that quote. The work, price and other details MRC gives you for your job are the ones that apply.</p><h2>Rush service</h2><p>Rush service is optional and costs an additional $130.</p>
        """
    prefix = "../"
    canonical = f"{DOMAIN}/{kind}/"
    page_title = f"{title} | Graphics Repair Canada"
    schema = {"@context": "https://schema.org", "@type": "WebPage", "name": page_title,
              "description": description, "url": canonical,
              "primaryImageOfPage": f"{DOMAIN}/assets/gpu-repair.webp"}
    return f"""<!DOCTYPE html><html lang="en-CA"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="description" content="{description}"><meta name="robots" content="index,follow"><meta name="referrer" content="strict-origin-when-cross-origin"><meta http-equiv="Content-Security-Policy" content="default-src 'self'; img-src 'self' {POSTHOG_ORIGINS} https://bzr.openai.com https://www.facebook.com https://alb.reddit.com https://www.redditstatic.com https://*.google-analytics.com https://*.googletagmanager.com; style-src 'self'; script-src 'self' 'wasm-unsafe-eval' {NOTOMO_ORIGIN}/n.js {NOTOMO_ORIGIN}/n-rrweb.js {POSTHOG_ORIGINS} https://bzrcdn.openai.com https://connect.facebook.net https://www.redditstatic.com https://www.googletagmanager.com; connect-src {NOTOMO_ORIGIN}/collect {NOTOMO_ORIGIN}/replay {NOTOMO_CONFIG_SRC} {NOTOMO_LINK_SRC} {POSTHOG_ORIGINS} https://bzr.openai.com https://www.facebook.com https://connect.facebook.net https://alb.reddit.com https://www.redditstatic.com https://*.google-analytics.com https://*.analytics.google.com https://*.googletagmanager.com; object-src 'none'; base-uri 'self'"><title>{page_title}</title><link rel="canonical" href="{canonical}"><meta property="og:type" content="website"><meta property="og:site_name" content="Graphics Repair Canada"><meta property="og:title" content="{page_title}"><meta property="og:description" content="{description}"><meta property="og:url" content="{canonical}"><meta property="og:image" content="{DOMAIN}/assets/gpu-repair.webp"><meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{page_title}"><meta name="twitter:description" content="{description}"><meta name="twitter:image" content="{DOMAIN}/assets/gpu-repair.webp"><link rel="stylesheet" href="{prefix}assets/style.css"><link rel="icon" href="{prefix}assets/favicon.svg" type="image/svg+xml"><script type="application/ld+json">{json.dumps(schema, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')}</script><script defer src="/assets/ga4.js"></script>{notomo_script()}{contact_scripts()}</head><body data-locale="en" data-default-country="CA">{META_FALLBACK}{header(LOCALES['en'], 'en', asset_prefix=prefix, anchor_prefix='/')}<main id="main"><section class="legal"><div class="shell legal-copy"><p class="eyebrow">MRC · Updated {LEGAL_REVIEWED_DATE}</p><h1>{title}</h1><p class="lede">{description}</p>{body}<p><a class="button" href="/#contact">Start a repair</a></p></div></section></main>{footer(LOCALES['en'], 'en', asset_prefix=prefix)}</body></html>"""


def render_not_found() -> str:
    title = "Page not found"
    description = "The requested page does not exist. Return to the Graphics Repair Canada home page."
    return f"""<!DOCTYPE html><html lang="en-CA"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="description" content="{description}"><meta name="robots" content="noindex,follow"><meta name="referrer" content="strict-origin-when-cross-origin"><meta http-equiv="Content-Security-Policy" content="default-src 'self'; img-src 'self' {POSTHOG_ORIGINS} https://bzr.openai.com https://www.facebook.com https://alb.reddit.com https://www.redditstatic.com https://*.google-analytics.com https://*.googletagmanager.com; style-src 'self'; script-src 'self' 'wasm-unsafe-eval' {NOTOMO_ORIGIN}/n.js {NOTOMO_ORIGIN}/n-rrweb.js {POSTHOG_ORIGINS} https://bzrcdn.openai.com https://connect.facebook.net https://www.redditstatic.com https://www.googletagmanager.com; connect-src {NOTOMO_ORIGIN}/collect {NOTOMO_ORIGIN}/replay {NOTOMO_CONFIG_SRC} {NOTOMO_LINK_SRC} {POSTHOG_ORIGINS} https://bzr.openai.com https://www.facebook.com https://connect.facebook.net https://alb.reddit.com https://www.redditstatic.com https://*.google-analytics.com https://*.analytics.google.com https://*.googletagmanager.com; object-src 'none'; base-uri 'self'"><title>{title} | Graphics Repair Canada</title><link rel="stylesheet" href="/assets/style.css"><link rel="icon" href="/assets/favicon.svg" type="image/svg+xml"><script defer src="/assets/ga4.js"></script>{notomo_script()}{contact_scripts()}</head><body data-locale="en" data-default-country="CA">{META_FALLBACK}{header(LOCALES['en'], 'en', asset_prefix='/', anchor_prefix='/')}<main id="main"><section class="legal"><div class="shell legal-copy"><p class="eyebrow">MRC</p><h1>{title}</h1><p class="lede">{description}</p><p><a class="button" href="/">Return home</a></p></div></section></main>{footer(LOCALES['en'], 'en', asset_prefix='/')}</body></html>"""


def build() -> None:
    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    (OUTPUT / "assets").mkdir(parents=True)
    contact_embed = OUTPUT / "contact-embed"
    contact_embed.mkdir()
    for source in CONTACT_EMBED_SOURCE.iterdir():
        if source.is_file():
            shutil.copy2(source, contact_embed / source.name)
    fallback = OUTPUT / "js"
    fallback.mkdir()
    shutil.copy2(CONTACT_FALLBACK_SOURCE, fallback / "contact-form.min.js")
    for source in (SOURCE / "assets").iterdir():
        if source.is_file():
            shutil.copy2(source, OUTPUT / "assets" / source.name)
    asset_map = {
        ROOT / "docs/SVG/MRC_Logo_Main_Color.svg": OUTPUT / "assets/mrc-logo.svg",
        ROOT / "docs/SVG/MRC_Logo_Secondary_White.svg": OUTPUT / "assets/mrc-logo-white.svg",
        ROOT / "docs/images/graphics_card_repair.webp": OUTPUT / "assets/gpu-repair.webp",
        ROOT / "docs/boot-logo.svg": OUTPUT / "assets/favicon.svg",
        SOURCE / "favicon.ico": OUTPUT / "favicon.ico",
    }
    for source, destination in asset_map.items():
        if not source.is_file():
            raise FileNotFoundError(f"Required MRC source asset is missing: {source}")
        shutil.copy2(source, destination)
    for locale in LOCALE_ORDER:
        destination = OUTPUT if locale == "en" else OUTPUT / locale
        destination.mkdir(exist_ok=True)
        if locale != "en":
            localized_fallback = destination / "js"
            localized_fallback.mkdir()
            shutil.copy2(SOURCE / locale / "js/contact-form.min.js", localized_fallback / "contact-form.min.js")
        (destination / "index.html").write_text(render_index(locale), encoding="utf-8")
    for kind in ("privacy", "terms"):
        destination = OUTPUT / kind
        destination.mkdir()
        (destination / "index.html").write_text(render_legal(kind), encoding="utf-8")
    (OUTPUT / "404.html").write_text(render_not_found(), encoding="utf-8")
    (OUTPUT / "CNAME").write_text("graphicsrepair.ca\n", encoding="utf-8")
    (OUTPUT / ".nojekyll").write_text("", encoding="utf-8")
    (OUTPUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {DOMAIN}/sitemap.xml\n", encoding="utf-8")
    urls = [f"{DOMAIN}/", *(f"{DOMAIN}/{locale}/" for locale in LOCALE_ORDER if locale != "en"), f"{DOMAIN}/privacy/", f"{DOMAIN}/terms/"]
    sitemap = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(f"  <url><loc>{url}</loc></url>\n" for url in urls) + "</urlset>\n"
    (OUTPUT / "sitemap.xml").write_text(sitemap, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Build and run structural validation")
    parser.add_argument("--generate-favicon", action="store_true", help="Regenerate site/favicon.ico from the existing brand SVG (requires librsvg2-bin and python3-pil)")
    args = parser.parse_args()
    if args.generate_favicon:
        generate_favicon()
    build()
    if args.check:
        from tests.test_graphics_site import validate_site
        validate_site()
    print(f"Built {OUTPUT}")


if __name__ == "__main__":
    main()
