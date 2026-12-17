from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any, Iterable, Optional


def escape_xml(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def unescape_tally_text(value: str) -> str:
    return (
        value.replace("&apos;", "'")
        .replace("&quot;", '"')
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&amp;", "&")
    )


def local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def find_all(root: ET.Element, tag: str) -> list[ET.Element]:
    want = tag.upper()
    return [el for el in root.iter() if local_tag(el.tag).upper() == want]


def text_of(el: Optional[ET.Element]) -> str:
    if el is None or el.text is None:
        return ""
    return el.text.strip()


def child_text(parent: ET.Element, tag: str) -> str:
    want = tag.upper()
    for child in list(parent):
        if local_tag(child.tag).upper() == want:
            return text_of(child)
    return ""


_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")
_EMPTY_ANGLE_TAGS = re.compile(r"</?>")
_CHAR_REF = re.compile(r"&#x([0-9A-Fa-f]+);|&#([0-9]+);")


def _drop_illegal_char_ref(match: re.Match[str]) -> str:
    """Remove XML character references that are illegal in XML 1.0 (e.g. Tally &#4;)."""
    if match.group(1) is not None:
        code = int(match.group(1), 16)
    else:
        code = int(match.group(2))
    # Allowed: tab/LF/CR and >= space, excluding surrogates/nonchars roughly.
    if code in (0x9, 0xA, 0xD) or code >= 0x20:
        return match.group(0)
    return ""


def sanitize_tally_xml(text: str) -> str:
    """Tally often embeds illegal XML char refs / empty <> tags / control chars."""
    text = text.lstrip("\ufeff")
    text = _CHAR_REF.sub(_drop_illegal_char_ref, text)
    text = _CONTROL_CHARS.sub("", text)
    text = _EMPTY_ANGLE_TAGS.sub("", text)
    return text


def parse_xml(raw: str | bytes) -> ET.Element:
    if isinstance(raw, bytes):
        # Tally sometimes returns UTF-16
        if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
            text = raw.decode("utf-16")
        else:
            text = raw.decode("utf-8", errors="replace")
    else:
        text = raw
    text = sanitize_tally_xml(text)
    # TDL reports often omit <ENVELOPE> and start at a custom root.
    stripped = text.lstrip()
    if stripped.startswith("<") and not stripped.upper().startswith("<ENVELOPE"):
        text = f"<ENVELOPE>{text}</ENVELOPE>"
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        # Last resort: drop remaining broken entity refs.
        text = re.sub(r"&#x?[0-9A-Fa-f]+;", "", text)
        return ET.fromstring(text)


def tally_response_fault(text: str) -> Optional[str]:
    if "<LINEERROR>" in text:
        m = re.search(r"<LINEERROR>([\s\S]*?)</LINEERROR>", text)
        raw = (m.group(1) if m else "Tally returned an error").strip()
        return unescape_tally_text(raw)
    if "Memory Access Violation" in text or "c0000005" in text:
        return (
            "Tally crashed while processing the request. "
            "Try quantity only, or restart Tally and retry."
        )
    return None


def is_missing_report_fault(fault: Optional[str]) -> bool:
    if not fault:
        return False
    return bool(
        re.search(r"could not find (report|collection)", fault, re.I)
        or re.search(r"unknown report", fault, re.I)
    )


def int_tag(text: str, tag: str) -> int:
    m = re.search(rf"<{tag}>(\d+)</{tag}>", text, re.I)
    return int(m.group(1)) if m else 0
