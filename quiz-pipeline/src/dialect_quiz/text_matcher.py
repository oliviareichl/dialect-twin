"""Dialect text normalization, Kölner Phonetik, Levenshtein, PMI alignment, and QuestionMatcher."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass

from rapidfuzz.distance import Levenshtein

from .constants import (
    AMBIG_MARGIN,
    HOMOGRAPH_SENTINEL,
    LEV_WEIGHT,
    MAX_MULTI_SEGMENTS,
    MIN_FUZZY_FREQUENCY,
    MIN_MATCH_SCORE,
    MULTI_ANSWER_SPLIT_RE,
    NA_CODE,
    PHON_WEIGHT,
    PMI_WEIGHT,
    STR_SIM_CUTOFF,
)
from .pmi_align import PmiAlignmentModel

_OUTER_PUNCT_RE = re.compile(r"^[^a-z0-9äöüß]+|[^a-z0-9äöüß]+$")
_MULTI_SPACE_RE = re.compile(r"\s+")
_NON_ASCII_LETTERS_RE = re.compile(r"[^a-z]")


@dataclass(frozen=True)
class SimilarityConfig:
    lev_weight: float = LEV_WEIGHT
    phon_weight: float = PHON_WEIGHT
    pmi_weight: float = PMI_WEIGHT
    pmi_model: PmiAlignmentModel | None = None

    @classmethod
    def from_pmi_weight(
        cls,
        pmi_weight: float = 0.0,
        phon_ratio: float = 0.30,
        pmi_model: PmiAlignmentModel | None = None,
    ) -> SimilarityConfig:
        """Construct normalized weights (lev + phon + pmi == 1.0)."""
        w_pmi = float(pmi_weight) if pmi_model is not None else 0.0
        w_pmi = max(0.0, min(1.0, w_pmi))
        rem = 1.0 - w_pmi
        w_phon = rem * max(0.0, min(1.0, float(phon_ratio)))
        w_lev = rem - w_phon
        return cls(lev_weight=w_lev, phon_weight=w_phon, pmi_weight=w_pmi, pmi_model=pmi_model)


def normalize_dialect(raw: str | None) -> str:
    """Normalize German/Austrian dialect text consistently across Python and TypeScript.

    Steps: Unicode NFC -> NBSP to space -> capital ẞ to ß -> lowercase ->
    strip outer non-alphanumeric chars (keeping ä, ö, ü, ß) -> collapse whitespace.
    """
    if not raw:
        return ""
    s = unicodedata.normalize("NFC", raw)
    s = s.replace("\u00a0", " ").replace("ẞ", "ß").lower()
    s = _OUTER_PUNCT_RE.sub("", s)
    s = _MULTI_SPACE_RE.sub(" ", s).strip()
    return s


def koelner_phonetik(text: str) -> str:
    """Postel (1969) Kölner Phonetik phonetic encoding for German text.

    Returns '' if no alphabetic characters survive normalization.
    """
    if not text:
        return ""
    s = unicodedata.normalize("NFC", text).replace("ẞ", "ß").lower()
    s = (
        s.replace("ä", "a")
        .replace("ö", "o")
        .replace("ü", "u")
        .replace("ß", "ss")
    )
    s = _NON_ASCII_LETTERS_RE.sub("", s)
    if not s:
        return ""

    codes: list[str] = []
    n_len = len(s)
    for i, ch in enumerate(s):
        prev_ch = s[i - 1] if i > 0 else ""
        next_ch = s[i + 1] if i + 1 < n_len else ""

        if ch in {"a", "e", "i", "j", "o", "u", "y"}:
            codes.append("0")
        elif ch == "h":
            continue
        elif ch == "b":
            codes.append("1")
        elif ch == "p":
            codes.append("3" if next_ch == "h" else "1")
        elif ch in {"d", "t"}:
            codes.append("8" if next_ch in {"c", "s", "z"} else "2")
        elif ch in {"f", "v", "w"}:
            codes.append("3")
        elif ch in {"g", "k", "q"}:
            codes.append("4")
        elif ch == "c":
            if i == 0:
                codes.append("4" if next_ch in {"a", "h", "k", "l", "o", "q", "r", "u", "x"} else "8")
            elif prev_ch in {"s", "z"}:
                codes.append("8")
            else:
                codes.append("4" if next_ch in {"a", "h", "k", "o", "q", "u", "x"} else "8")
        elif ch == "x":
            if prev_ch in {"c", "k", "q"}:
                codes.append("8")
            else:
                codes.append("4")
                codes.append("8")
        elif ch == "l":
            codes.append("5")
        elif ch in {"m", "n"}:
            codes.append("6")
        elif ch == "r":
            codes.append("7")
        elif ch in {"s", "z"}:
            codes.append("8")

    if not codes:
        return ""

    deduped: list[str] = [codes[0]]
    for digit in codes[1:]:
        if digit != deduped[-1]:
            deduped.append(digit)

    result = [deduped[0]] + [d for d in deduped[1:] if d != "0"]
    return "".join(result)


def normalized_levenshtein(a: str, b: str) -> float:
    """Return 1 - edit_distance / max(len(a), len(b)), or 0.0 if both strings are empty."""
    max_len = max(len(a), len(b))
    if max_len == 0:
        return 0.0
    dist = Levenshtein.distance(a, b)
    return 1.0 - (dist / max_len)


def blended_similarity(
    a: str,
    b: str,
    phon_a: str | None = None,
    phon_b: str | None = None,
    sim_config: SimilarityConfig | None = None,
) -> float:
    """Compute similarity combining Levenshtein, Kölner Phonetik, and optional PMI alignment."""
    cfg = sim_config if sim_config is not None else SimilarityConfig()
    str_sim = normalized_levenshtein(a, b)

    w_pmi = cfg.pmi_weight if (cfg.pmi_weight > 0.0 and cfg.pmi_model is not None) else 0.0
    pmi_sim = cfg.pmi_model.normalized_similarity(a, b) if (w_pmi > 0.0 and cfg.pmi_model is not None) else 0.0

    w_lev = cfg.lev_weight
    w_phon = cfg.phon_weight
    if w_phon > 0.0:
        pa = koelner_phonetik(a) if phon_a is None else phon_a
        pb = koelner_phonetik(b) if phon_b is None else phon_b
        if not pa or not pb:
            # Redistribute phonetic weight to orthographic Levenshtein (preserves sum == 1.0)
            return (w_lev + w_phon) * str_sim + w_pmi * pmi_sim
        phon_sim = normalized_levenshtein(pa, pb)
        return w_lev * str_sim + w_phon * phon_sim + w_pmi * pmi_sim

    return w_lev * str_sim + w_pmi * pmi_sim


def split_normalized_segments(raw: str | None) -> list[str]:
    """Split multi-answer input on ',', '/', ';', newline, or standalone 'oder' (Unicode-safe).

    Returns deduplicated non-empty normalized segments in first-seen order.
    """
    if not raw:
        return []
    parts = MULTI_ANSWER_SPLIT_RE.split(raw)
    seen: set[str] = set()
    segments: list[str] = []
    for part in parts:
        norm = normalize_dialect(part)
        if norm and norm not in seen:
            seen.add(norm)
            segments.append(norm)
    return segments


@dataclass(frozen=True)
class FuzzyEntry:
    spelling: str
    phonetic: str
    variant_idx: int


class QuestionMatcher:
    """Per-question exact + fuzzy dialect matcher with order-invariant multi-answer resolution."""

    def __init__(
        self,
        num_variants: int,
        exact_lookup: dict[str, int],
        fuzzy_entries: list[FuzzyEntry],
        sim_config: SimilarityConfig | None = None,
    ) -> None:
        self.num_variants = num_variants
        self.ambig_index = num_variants
        self.unrec_index = num_variants + 1
        self.exact_lookup = exact_lookup
        self.fuzzy_entries = fuzzy_entries
        self.sim_config = sim_config if sim_config is not None else SimilarityConfig()

    @classmethod
    def fit(
        cls,
        raw_texts: list[str],
        variant_indices: list[int],
        num_variants: int,
        linguist_overrides: dict[str, int] | None = None,
        min_fuzzy_freq: int = MIN_FUZZY_FREQUENCY,
        sim_config: SimilarityConfig | None = None,
    ) -> QuestionMatcher:
        """Fit exact_lookup and fuzzy_entries strictly from provided labeled records."""
        overrides_norm: dict[str, int] = {}
        if linguist_overrides:
            for k, v in linguist_overrides.items():
                kn = normalize_dialect(k)
                if kn and 0 <= v < num_variants:
                    overrides_norm[kn] = v

        spelling_variants: dict[str, set[int]] = defaultdict(set)
        spelling_freq: Counter[tuple[str, int]] = Counter()

        for raw, v in zip(raw_texts, variant_indices):
            if v == NA_CODE or v < 0 or v >= num_variants:
                continue
            segs = split_normalized_segments(raw)
            if not segs:
                continue
            if len(segs) == 1:
                norm = segs[0]
                spelling_variants[norm].add(v)
                spelling_freq[(norm, v)] += 1
            else:
                full = normalize_dialect(raw)
                if full:
                    spelling_variants[full].add(v)
                    spelling_freq[(full, v)] += 1

        exact_lookup: dict[str, int] = {}
        for norm, variants_set in spelling_variants.items():
            if norm in overrides_norm:
                exact_lookup[norm] = overrides_norm[norm]
            elif len(variants_set) == 1:
                exact_lookup[norm] = next(iter(variants_set))
            else:
                exact_lookup[norm] = HOMOGRAPH_SENTINEL

        for norm, v in overrides_norm.items():
            exact_lookup[norm] = v

        fuzzy_entries: list[FuzzyEntry] = []
        seen_fuzzy: set[tuple[str, int]] = set()

        for norm in sorted(exact_lookup.keys()):
            v = exact_lookup[norm]
            if v == HOMOGRAPH_SENTINEL:
                continue
            freq = spelling_freq.get((norm, v), 0)
            if freq >= min_fuzzy_freq or norm in overrides_norm:
                key = (norm, v)
                if key not in seen_fuzzy:
                    seen_fuzzy.add(key)
                    fuzzy_entries.append(
                        FuzzyEntry(
                            spelling=norm,
                            phonetic=koelner_phonetik(norm),
                            variant_idx=v,
                        )
                    )

        return cls(
            num_variants=num_variants,
            exact_lookup=exact_lookup,
            fuzzy_entries=fuzzy_entries,
            sim_config=sim_config,
        )

    def match(self, raw_input: str | None) -> tuple[int, bool]:
        """Match a free-text dialect input to (outcome_idx, used_exact_lookup)."""
        full_norm = normalize_dialect(raw_input)
        if not full_norm:
            return (self.unrec_index, False)

        if full_norm in self.exact_lookup:
            hit = self.exact_lookup[full_norm]
            if hit >= 0:
                return (hit, True)
            return (self.ambig_index, True)

        segments = split_normalized_segments(raw_input)
        if not segments:
            return (self.unrec_index, False)
        if len(segments) > MAX_MULTI_SEGMENTS:
            return (self.ambig_index, False)

        scores = [0.0] * self.num_variants
        ambig_exact_hit = False
        cfg = self.sim_config

        for seg in segments:
            if seg in self.exact_lookup:
                hit = self.exact_lookup[seg]
                if hit >= 0:
                    if 1.0 > scores[hit]:
                        scores[hit] = 1.0
                else:
                    ambig_exact_hit = True
            else:
                seg_phon = koelner_phonetik(seg)
                for entry in self.fuzzy_entries:
                    str_sim = normalized_levenshtein(seg, entry.spelling)
                    if str_sim < STR_SIM_CUTOFF:
                        continue
                    blended = blended_similarity(
                        seg,
                        entry.spelling,
                        phon_a=seg_phon,
                        phon_b=entry.phonetic,
                        sim_config=cfg,
                    )
                    if blended > scores[entry.variant_idx]:
                        scores[entry.variant_idx] = blended

        if ambig_exact_hit:
            return (self.ambig_index, False)

        if self.num_variants == 0:
            return (self.unrec_index, False)

        best_idx = 0
        s1 = -1.0
        s2 = -1.0
        for v_idx, sc in enumerate(scores):
            if sc > s1:
                s2 = s1
                s1 = sc
                best_idx = v_idx
            elif sc > s2:
                s2 = sc

        if s1 < MIN_MATCH_SCORE:
            return (self.unrec_index, False)
        if self.num_variants >= 2 and (s1 - s2) < AMBIG_MARGIN:
            return (self.ambig_index, False)

        return (best_idx, False)

    def to_bundle_dict(self) -> dict[str, object]:
        """Serialize matcher tables for the runtime JSON bundle."""
        return {
            "exactLookup": dict(sorted(self.exact_lookup.items())),
            "fuzzySpellings": [
                {
                    "s": e.spelling,
                    "p": e.phonetic,
                    "v": e.variant_idx,
                }
                for e in self.fuzzy_entries
            ],
        }
