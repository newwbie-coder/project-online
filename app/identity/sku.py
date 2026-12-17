"""Exact SKU identity matching — ported from toy-shop-hub normalizeSku.

Never fuzzy. Never rename. Match key is case-fold + dash unify + whitespace collapse.
"""

from __future__ import annotations

import re
from typing import Any


def normalize_sku(text: Any) -> str:
    if text is None:
        return ""
    value = str(text)
    value = value.upper()
    value = value.replace("–", "-").replace("—", "-")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


_QUOTES = "'\"`\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f"


def clean_display_name(text: Any) -> str:
    """Customer-facing name: trim stray quotes/whitespace Tally data entry leaves behind.

    The SKU (exact Tally name) is never changed — orders post back to Tally with it.
    """
    if text is None:
        return ""
    value = re.sub(r"\s+", " ", str(text))
    return value.strip().strip(_QUOTES).strip()


def is_blank(value: Any) -> bool:
    return value is None or value == ""


_FIRST_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def first_number(text: Any) -> float | None:
    if text is None:
        return None
    cleaned = str(text).replace(",", "").strip()
    if not cleaned:
        return None
    m = _FIRST_NUMBER.search(cleaned)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def parse_tally_qty(text: Any) -> int:
    if text is None or text == "":
        return 0
    n = first_number(text)
    if n is None:
        return 0
    return max(0, int(n))


def parse_tally_price(text: Any) -> float | None:
    if text is None:
        return None
    return first_number(text)
