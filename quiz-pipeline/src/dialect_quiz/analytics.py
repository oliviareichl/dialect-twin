"""Offline analytics: Weighted PMI signature words and pairwise AMI/NMI variable redundancy."""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.metrics import adjusted_mutual_info_score, normalized_mutual_info_score

from .constants import (
    NA_CODE,
    SIGNATURE_MAX_WORDS,
    SIGNATURE_MIN_LIFT,
    SIGNATURE_MIN_REGIONAL_COUNT,
)


@dataclass(frozen=True)
class SignatureWord:
    question_id: str
    variable: str
    word: str
    lift: float
    score: float
    regional_count: int


def compute_signature_words(
    X: np.ndarray,
    bundeslaender: list[str],
    question_ids: list[str],
    variables: list[str],
    variants_per_q: list[list[str]],
    min_regional_count: int = SIGNATURE_MIN_REGIONAL_COUNT,
    min_lift: float = SIGNATURE_MIN_LIFT,
    max_words: int = SIGNATURE_MAX_WORDS,
) -> list[list[SignatureWord]]:
    """Extract up to `max_words` regionally distinctive signature words per participant.

    Score = P(v | R) * log2(P(v | R) / P(v)), computed strictly over non-NA records.
    Never backfills non-qualifying words (empty lists are valid).
    """
    n_participants, n_questions = X.shape
    if n_participants == 0 or n_questions == 0:
        return [[] for _ in range(n_participants)]

    unique_regions = sorted(set(bundeslaender))
    region_masks = {
        r: np.array([b == r for b in bundeslaender], dtype=bool)
        for r in unique_regions
    }

    # Precompute qualifying (q, v, region) -> SignatureWord
    qualifying: dict[tuple[int, int, str], SignatureWord] = {}

    for q in range(n_questions):
        col = X[:, q]
        valid = col != NA_CODE
        n_q_ans = int(valid.sum())
        if n_q_ans == 0:
            continue
        V = len(variants_per_q[q])
        global_counts = np.bincount(col[valid], minlength=V)

        for region in unique_regions:
            if region == "Unbekannt":
                continue
            r_valid = valid & region_masks[region]
            n_qr_ans = int(r_valid.sum())
            if n_qr_ans == 0:
                continue
            reg_counts = np.bincount(col[r_valid], minlength=V)

            for v in range(V):
                c_reg = int(reg_counts[v])
                if c_reg < min_regional_count:
                    continue
                c_glob = int(global_counts[v])
                if c_glob <= 0:
                    continue
                p_v = c_glob / n_q_ans
                p_v_given_r = c_reg / n_qr_ans
                lift = p_v_given_r / p_v
                if lift < min_lift:
                    continue
                score = p_v_given_r * math.log2(lift)
                qualifying[(q, v, region)] = SignatureWord(
                    question_id=question_ids[q],
                    variable=variables[q],
                    word=variants_per_q[q][v],
                    lift=float(lift),
                    score=float(score),
                    regional_count=c_reg,
                )

    result: list[list[SignatureWord]] = []
    for i in range(n_participants):
        region = bundeslaender[i]
        cands: list[SignatureWord] = []
        for q in range(n_questions):
            v = int(X[i, q])
            if v == NA_CODE:
                continue
            sig = qualifying.get((q, v, region))
            if sig is not None:
                cands.append(sig)
        cands.sort(key=lambda s: (-s.score, -s.lift, s.question_id))
        result.append(cands[:max_words])

    return result


def compute_variable_redundancy(
    X: np.ndarray,
    question_ids: list[str],
) -> list[dict[str, object]]:
    """Compute pairwise-complete AMI and NMI (arithmetic mean) for all unordered question pairs."""
    n_questions = X.shape[1]
    rows: list[dict[str, object]] = []

    for a in range(n_questions):
        col_a = X[:, a]
        for b in range(a + 1, n_questions):
            col_b = X[:, b]
            mask = (col_a != NA_CODE) & (col_b != NA_CODE)
            n_pair = int(mask.sum())
            if n_pair == 0:
                rows.append(
                    {
                        "q_a": question_ids[a],
                        "q_b": question_ids[b],
                        "n_pair": 0,
                        "ami": 0.0,
                        "nmi": 0.0,
                    }
                )
                continue

            ya = col_a[mask]
            yb = col_b[mask]
            # Guard constant variables on overlap
            if np.all(ya == ya[0]) and np.all(yb == yb[0]):
                ami = 0.0
                nmi = 0.0
            else:
                ami = float(adjusted_mutual_info_score(ya, yb, average_method="arithmetic"))
                nmi = float(normalized_mutual_info_score(ya, yb, average_method="arithmetic"))

            rows.append(
                {
                    "q_a": question_ids[a],
                    "q_b": question_ids[b],
                    "n_pair": n_pair,
                    "ami": round(ami, 6),
                    "nmi": round(nmi, 6),
                }
            )

    rows.sort(key=lambda r: (-float(r["ami"]), str(r["q_a"]), str(r["q_b"])))
    return rows


def write_redundancy_csv(rows: list[dict[str, object]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["q_a", "q_b", "n_pair", "ami", "nmi"])
        writer.writeheader()
        writer.writerows(rows)
