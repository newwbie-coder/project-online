"""Catalogue access links stored on the WordPress site.

The shop desk creates a link. Each new phone that opens it gives a shop name and
mobile number on the website, and those registrations are read back here.

A link line is `Name|code` or `Name|code|slug1,slug2`. The optional third part limits
that link to those catalogues (WooCommerce category slugs).
"""

from __future__ import annotations

import csv
import io
import json
import secrets
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from app.core.settings import get_settings

LINKS_KEY = "bunty_catalogue_access_links"
VISITORS_KEY = "bunty_catalogue_visitors"
IST = ZoneInfo("Asia/Kolkata")


class AccessLinkError(RuntimeError):
    """Something the shop desk can show as-is."""


def _settings():
    settings = get_settings()
    if not (
        settings.wc_base_url.strip()
        and settings.wp_username.strip()
        and settings.wp_app_password.strip()
    ):
        raise AccessLinkError(
            "WordPress is not connected yet. Set WP_USERNAME and WP_APP_PASSWORD, then try again."
        )
    return settings


def _request(method: str, payload: dict | None = None) -> dict:
    settings = _settings()
    url = settings.wc_base_url.rstrip("/") + "/wp-json/wp/v2/settings"
    try:
        with httpx.Client(timeout=40) as client:
            res = client.request(
                method,
                url,
                json=payload,
                auth=(settings.wp_username, settings.wp_app_password),
            )
    except httpx.HTTPError as exc:
        raise AccessLinkError(f"Could not reach the website: {exc}") from exc
    if res.status_code >= 300:
        raise AccessLinkError(f"The website refused the change ({res.status_code}).")
    data = res.json()
    if not isinstance(data, dict):
        raise AccessLinkError("Unexpected reply from the website.")
    return data


def _parse_links(raw: str) -> list[tuple[str, str, list[str]]]:
    rows: list[tuple[str, str, list[str]]] = []
    for line in (raw or "").splitlines():
        line = line.strip()
        if "|" not in line:
            continue
        parts = [part.strip() for part in line.split("|", 2)]
        label, token = parts[0], parts[1]
        slugs = [s.strip() for s in parts[2].split(",") if s.strip()] if len(parts) == 3 else []
        if label and len(token) >= 8:
            rows.append((label, token, slugs))
    return rows


def _format_links(rows: list[tuple[str, str, list[str]]]) -> str:
    lines = []
    for label, token, slugs in rows:
        line = f"{label}|{token}"
        if slugs:
            line += "|" + ",".join(slugs)
        lines.append(line)
    return "\n".join(lines)


def _parse_visitors(raw: str) -> list[dict]:
    try:
        data = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _when(iso: str) -> str:
    try:
        parsed = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return ""
    return parsed.astimezone(IST).strftime("%d %b %Y, %I:%M %p")


def _mobile_display(digits: str) -> str:
    if len(digits) == 10:
        return f"+91 {digits[:5]} {digits[5:]}"
    if len(digits) == 12 and digits.startswith("91"):
        rest = digits[2:]
        return f"+91 {rest[:5]} {rest[5:]}"
    return digits


def _wa_digits(digits: str) -> str:
    if len(digits) == 10:
        return "91" + digits
    return digits


def _clean_label(label: str) -> str:
    cleaned = " ".join((label or "").split()).strip()
    if "|" in cleaned or not 2 <= len(cleaned) <= 60:
        raise AccessLinkError(
            "Give the link a name, 2 to 60 characters, such as the salesperson or the shop."
        )
    return cleaned


def _clean_slugs(slugs: list[str] | None) -> list[str]:
    out: list[str] = []
    for slug in slugs or []:
        slug = slug.strip().lower()
        if slug and all(ch.isalnum() or ch == "-" for ch in slug) and slug not in out:
            out.append(slug)
    return out


def list_access() -> list[dict]:
    data = _request("GET")
    site = _settings().wc_base_url.rstrip("/")
    by_token: dict[str, list[dict]] = {}
    for row in _parse_visitors(str(data.get(VISITORS_KEY) or "[]")):
        if not isinstance(row, dict):
            continue
        token = str(row.get("token") or "")
        shop = str(row.get("shop") or "").strip()
        mobile = "".join(ch for ch in str(row.get("mobile") or "") if ch.isdigit())
        if not token or not shop:
            continue
        by_token.setdefault(token, []).append(
            {
                "shop": shop,
                "mobile": _mobile_display(mobile),
                "wa": _wa_digits(mobile),
                "when": _when(str(row.get("at") or "")),
            }
        )

    links = []
    for label, token, slugs in _parse_links(str(data.get(LINKS_KEY) or "")):
        links.append(
            {
                "label": label,
                "token": token,
                "url": f"{site}/?access={quote(token)}",
                "slugs": slugs,
                "visitors": list(reversed(by_token.get(token, []))),
            }
        )
    return links


def create_link(label: str, slugs: list[str] | None = None) -> dict:
    label = _clean_label(label)
    data = _request("GET")
    existing = _parse_links(str(data.get(LINKS_KEY) or ""))
    token = secrets.token_urlsafe(12)
    while any(token == got for _, got, _ in existing):
        token = secrets.token_urlsafe(12)
    existing.append((label, token, _clean_slugs(slugs)))
    _request("POST", {LINKS_KEY: _format_links(existing)})
    url = f"{_settings().wc_base_url.rstrip('/')}/?access={quote(token)}"
    return {"label": label, "token": token, "url": url}


def update_link_catalogues(token: str, slugs: list[str] | None) -> str:
    token = (token or "").strip()
    data = _request("GET")
    rows = _parse_links(str(data.get(LINKS_KEY) or ""))
    updated = []
    name = ""
    for label, got, old in rows:
        if got == token:
            name = label
            updated.append((label, got, _clean_slugs(slugs)))
        else:
            updated.append((label, got, old))
    if not name:
        raise AccessLinkError("That link could not be found.")
    _request("POST", {LINKS_KEY: _format_links(updated)})
    return name


def revoke_link(token: str) -> str:
    token = (token or "").strip()
    if len(token) < 8:
        raise AccessLinkError("That link could not be found.")
    data = _request("GET")
    rows = _parse_links(str(data.get(LINKS_KEY) or ""))
    kept = [row for row in rows if row[1] != token]
    removed = next((row[0] for row in rows if row[1] == token), "")
    if not removed:
        raise AccessLinkError("That link is already switched off.")
    visitors = [
        row
        for row in _parse_visitors(str(data.get(VISITORS_KEY) or "[]"))
        if not (isinstance(row, dict) and str(row.get("token") or "") == token)
    ]
    _request(
        "POST",
        {LINKS_KEY: _format_links(kept), VISITORS_KEY: json.dumps(visitors, ensure_ascii=False)},
    )
    return removed


def visitors_csv() -> str:
    """Every shop that opened any link, as a spreadsheet."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Link", "Shop", "Mobile", "Opened"])
    for link in list_access():
        for person in link["visitors"]:
            writer.writerow(
                [_csv_safe(link["label"]), _csv_safe(person["shop"]), person["wa"], person["when"]]
            )
    return out.getvalue()


def _csv_safe(value: str) -> str:
    """Stop a shop name such as '=1+1' from running as a spreadsheet formula."""
    value = str(value)
    return "'" + value if value[:1] in {"=", "+", "-", "@", "\t", "\r"} else value
