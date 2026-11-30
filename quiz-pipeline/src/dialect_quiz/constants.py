"""Shared mathematical, matcher, and engine constants (Python <-> TypeScript contract)."""

from __future__ import annotations

import math
import re

# Matrix sentinel for missing / NA survey response (uint8)
NA_CODE: int = 255

# Exact-lookup sentinel for unresolved homographs (internal to matcher only)
HOMOGRAPH_SENTINEL: int = -1

# Matcher similarity defaults (can be overridden per bundle via CV/Optuna)
LEV_WEIGHT: float = 0.70
PHON_WEIGHT: float = 0.30
PMI_WEIGHT: float = 0.0
STR_SIM_CUTOFF: float = 0.40
MIN_MATCH_SCORE: float = 0.55
AMBIG_MARGIN: float = 0.05
MAX_MULTI_SEGMENTS: int = 3
MIN_FUZZY_FREQUENCY: int = 2

# Cross-language safe multi-answer splitter (identical in Python & JS/TS; NO \b)
MULTI_ANSWER_SPLIT_RE = re.compile(r"(?:[,/;\n]+|\s+oder\s+)", re.IGNORECASE)

# Calibration & tempering defaults
DIRICHLET_DIAG: float = 1.5
DIRICHLET_OFF_TOTAL: float = 0.25
FREQ_SMOOTHING_ALPHA: float = 2.0
FREQ_FLOOR_BASE: float = 0.005
MAX_NEUTRAL_RATE: float = 0.98
DEFAULT_DELTA: float = 0.15
DEFAULT_TEMPERATURE: float = 1.6
DEFAULT_CLUSTER_THRESHOLD: float = 0.20
DEFAULT_TAU_CANDIDATES: tuple[float, ...] = (0.15, 0.20, 0.25, 0.30, 0.35, 0.40)

# Quiz engine & region-guarded stopping rules
MAX_STEPS: int = 10
MIN_EARLY_STOP_STEPS: int = 6
MIN_EARLY_STOP_RECOGNIZED: int = 3
LOW_MARGINAL_IG_BITS: float = 0.02
TWIN_CONVERGED_TOP_PROB: float = 0.65
TWIN_CONVERGED_RATIO: float = 2.5
TWIN_CONVERGED_MAX_REG_ENTROPY: float = 0.65
REGION_CONVERGED_MIN_STEPS: int = 7
REGION_CONVERGED_MAX_ENTROPY: float = 0.35
REGION_CONVERGED_MAX_IG: float = 0.20
INSUFFICIENT_ENTROPY_REDUCTION: float = 0.01

# Numerical tolerances
PROB_TOL: float = 1e-12
XLOG2_EPS: float = 1e-15

# Signature word thresholds (Weighted PMI)
SIGNATURE_MIN_REGIONAL_COUNT: int = 10
SIGNATURE_MIN_LIFT: float = 1.5
SIGNATURE_MAX_WORDS: int = 4

# Bundle schema version (v2 adds per-question tau, temperature, stopping params, optional PMI costs)
SCHEMA_VERSION: int = 2


def xlog2(x: float) -> float:
    """Safe x * log2(x) returning 0.0 for x <= 1e-15."""
    return x * math.log2(x) if x > XLOG2_EPS else 0.0


def fnv1a_32(text: str) -> int:
    """Standard 32-bit FNV-1a hash over UTF-8 bytes (matches TypeScript bit-for-bit)."""
    h = 0x811C9DC5
    for byte in text.encode("utf-8"):
        h ^= byte
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h
