"""Austrian PLZ -> Bundesland mapping and strict participant metadata sanitization."""

from __future__ import annotations

import re

BUNDESLAENDER = (
    "Burgenland",
    "Kärnten",
    "Niederösterreich",
    "Oberösterreich",
    "Salzburg",
    "Steiermark",
    "Tirol",
    "Vorarlberg",
    "Wien",
    "Unbekannt",
)

# Known cross-border Austrian postal ranges
# - Braunau/Innviertel & Mondsee (5xxx postal zone in Oberösterreich)
_OOE_5XXX_RANGES = (
    (5120, 5145),
    (5211, 5282),
    (5310, 5311),
)
# - Northern Burgenland exceptions in 2xxx postal zone
_BGLD_2XXX_CODES = {2421, 2422, 2423, 2424, 2425}

_CITY_TO_BUNDESLAND = {
    "wien": "Wien",
    "vienna": "Wien",
    "graz": "Steiermark",
    "linz": "Oberösterreich",
    "salzburg": "Salzburg",
    "innsbruck": "Tirol",
    "klagenfurt": "Kärnten",
    "klagenfurt am wörthersee": "Kärnten",
    "villach": "Kärnten",
    "wels": "Oberösterreich",
    "steyr": "Oberösterreich",
    "st. pölten": "Niederösterreich",
    "sankt pölten": "Niederösterreich",
    "krems": "Niederösterreich",
    "krems an der donau": "Niederösterreich",
    "wiener neustadt": "Niederösterreich",
    "bregenz": "Vorarlberg",
    "dornbirn": "Vorarlberg",
    "feldkirch": "Vorarlberg",
    "bludenz": "Vorarlberg",
    "eisenstadt": "Burgenland",
    "leoben": "Steiermark",
    "lienz": "Tirol",
}

_EMAIL_OR_URL_RE = re.compile(r"(@|https?://|www\.)", re.IGNORECASE)
_LONG_DIGITS_RE = re.compile(r"\d{5,}")
_FOUR_DIGIT_PLZ_RE = re.compile(r"^\d{4}$")
_NON_MEANINGFUL_VALUES = {
    "",
    "-",
    "--",
    "/",
    "?",
    "nein",
    "keine",
    "keinen",
    "keiner",
    "keine angabe",
    "k.a.",
    "n/a",
    "unbekannt",
    "weiß nicht",
    "weiss nicht",
    "nix",
    "nichts",
}


def is_suspicious_pii(value: str) -> bool:
    """Return True if a metadata cell looks like an email, URL, or corrupted PII."""
    text = value.strip()
    if not text:
        return False
    if _EMAIL_OR_URL_RE.search(text):
        return True
    if _LONG_DIGITS_RE.search(text):
        return True
    return False


def map_plz_to_bundesland(plz: str | None, ort: str | None = None) -> str:
    """Map a 4-digit Austrian PLZ (with city-name fallback) to a Bundesland."""
    raw_plz = (plz or "").strip()
    if _FOUR_DIGIT_PLZ_RE.match(raw_plz):
        code = int(raw_plz)
        if 1000 <= code <= 1999:
            return "Wien"
        if code in _BGLD_2XXX_CODES:
            return "Burgenland"
        if 2000 <= code <= 3999:
            return "Niederösterreich"
        if 4000 <= code <= 4999:
            return "Oberösterreich"
        if 5000 <= code <= 5999:
            for lo, hi in _OOE_5XXX_RANGES:
                if lo <= code <= hi:
                    return "Oberösterreich"
            return "Salzburg"
        if 6000 <= code <= 6699:
            return "Tirol"
        if 6700 <= code <= 6999:
            return "Vorarlberg"
        if 7000 <= code <= 7999:
            return "Burgenland"
        if 8000 <= code <= 8999:
            return "Steiermark"
        if 9000 <= code <= 9899:
            return "Kärnten"
        if 9900 <= code <= 9999:
            return "Tirol"

    # Clean city-name fallback (e.g., when PLZ cell contains "Wien" or "Graz")
    for candidate in (raw_plz, (ort or "").strip()):
        if candidate and not is_suspicious_pii(candidate):
            mapped = _CITY_TO_BUNDESLAND.get(candidate.lower())
            if mapped:
                return mapped

    return "Unbekannt"


def sanitize_plz(raw_plz: str | None) -> str | None:
    """Return a clean 4-digit Austrian PLZ or None if missing, non-numeric, or PII-like."""
    text = (raw_plz or "").strip()
    if not text or is_suspicious_pii(text):
        return None
    if not _FOUR_DIGIT_PLZ_RE.match(text):
        return None
    return text


def sanitize_ort(raw_ort: str | None) -> str | None:
    """Return a clean locality name or None if empty, numeric, or PII-like."""
    text = re.sub(r"\s+", " ", (raw_ort or "").strip())
    if not text or is_suspicious_pii(text):
        return None
    if text.lower() in _NON_MEANINGFUL_VALUES:
        return None
    if text.isdigit() or len(text) > 64:
        return None
    # Require at least 2 alphabetic characters
    if sum(ch.isalpha() for ch in text) < 2:
        return None
    return text


def sanitize_dialect_name(raw_name: str | None) -> str | None:
    """Return a clean self-reported dialect name or None."""
    text = re.sub(r"\s+", " ", (raw_name or "").strip().strip("\"'"))
    if not text or is_suspicious_pii(text):
        return None
    if text.lower() in _NON_MEANINGFUL_VALUES:
        return None
    if sum(ch.isalpha() for ch in text) < 2:
        return None
    if len(text) > 60:
        text = text[:57].rstrip() + "..."
    return text


def parse_birth_decade(raw_year: str | None) -> str | None:
    """Convert a valid birth year (1900..2025) into a privacy-preserving decade label."""
    text = (raw_year or "").strip()
    if not text.isdigit():
        return None
    year = int(text)
    if not (1900 <= year <= 2025):
        return None
    decade = (year // 10) * 10
    return f"{decade}er"
