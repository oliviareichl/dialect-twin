"""Decoupled out-of-fold two-channel observation matrix calibration (C_q = B_q @ M_q)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from .constants import (
    DIRICHLET_DIAG,
    DIRICHLET_OFF_TOTAL,
    FREQ_FLOOR_BASE,
    FREQ_SMOOTHING_ALPHA,
    MAX_NEUTRAL_RATE,
    NA_CODE,
    PROB_TOL,
)
from .text_matcher import QuestionMatcher


@dataclass
class MatcherChannelStats:
    M_q: np.ndarray  # Shape (V, V + 2)
    f_q: np.ndarray  # Shape (V,)
    u_q: float  # Pooled OOF UNREC rate
    m_q: float  # Pooled OOF AMBIG rate
    n_valid: int
    n_exact_hits: int
    n_fuzzy_hits: int
    n_recognized_correct: int
    n_ambig: int
    n_unrec: int


def stratified_fold_indices(labels: list[int], n_folds: int = 5, seed: int = 42) -> list[int]:
    """Deterministic stratified fold assignment handling rare classes via round-robin."""
    rng = np.random.default_rng(seed)
    by_class: dict[int, list[int]] = defaultdict(list)
    for idx, lbl in enumerate(labels):
        by_class[int(lbl)].append(idx)

    folds = [0] * len(labels)
    rare_pool: list[int] = []

    for lbl in sorted(by_class.keys()):
        members = by_class[lbl]
        perm = rng.permutation(len(members))
        shuffled = [members[i] for i in perm]
        if len(shuffled) < n_folds:
            rare_pool.extend(shuffled)
        else:
            for k, idx in enumerate(shuffled):
                folds[idx] = k % n_folds

    if rare_pool:
        perm = rng.permutation(len(rare_pool))
        for k, p_idx in enumerate(perm):
            folds[rare_pool[p_idx]] = k % n_folds

    return folds


def fit_matcher_channel(
    raw_texts: list[str],
    variant_indices: list[int],
    num_variants: int,
    linguist_overrides: dict[str, int] | None = None,
    n_folds: int = 5,
    seed: int = 42,
) -> MatcherChannelStats:
    """Calibrate M_q, f_q, u_q, m_q via inner participant-stratified 5-fold OOF replay.

    Never evaluates QuestionMatcher on records used to construct exact_lookup.
    """
    valid_texts: list[str] = []
    valid_labels: list[int] = []
    for raw, v in zip(raw_texts, variant_indices):
        if v != NA_CODE and 0 <= v < num_variants:
            valid_texts.append(raw)
            valid_labels.append(int(v))

    n_valid = len(valid_labels)
    if num_variants <= 0:
        raise ValueError("num_variants must be >= 1")

    # Counts matrix over recognized outcomes (V x V)
    conf = np.zeros((num_variants, num_variants), dtype=np.float64)
    n_ambig = 0
    n_unrec = 0
    n_exact_hits = 0
    n_fuzzy_hits = 0
    n_rec_correct = 0

    if n_valid >= 2:
        eff_folds = min(n_folds, n_valid)
        fold_ids = stratified_fold_indices(valid_labels, n_folds=eff_folds, seed=seed)

        for fold in range(eff_folds):
            tr_texts = [t for t, f in zip(valid_texts, fold_ids) if f != fold]
            tr_labels = [y for y, f in zip(valid_labels, fold_ids) if f != fold]
            matcher = QuestionMatcher.fit(
                tr_texts, tr_labels, num_variants, linguist_overrides=linguist_overrides
            )

            for raw, true_v, f in zip(valid_texts, valid_labels, fold_ids):
                if f != fold:
                    continue
                obs_y, used_exact = matcher.match(raw)
                if obs_y == matcher.ambig_index:
                    n_ambig += 1
                elif obs_y == matcher.unrec_index:
                    n_unrec += 1
                else:
                    conf[true_v, obs_y] += 1.0
                    if used_exact:
                        n_exact_hits += 1
                    else:
                        n_fuzzy_hits += 1
                    if obs_y == true_v:
                        n_rec_correct += 1

    # Pooled neutral rates u_q (UNREC) and m_q (AMBIG)
    if n_valid > 0:
        u_q = n_unrec / n_valid
        m_q = 0.0 if num_variants == 1 else (n_ambig / n_valid)
    else:
        u_q = 0.10
        m_q = 0.0 if num_variants == 1 else 0.05

    neutral_sum = u_q + m_q
    if neutral_sum > MAX_NEUTRAL_RATE:
        scale = MAX_NEUTRAL_RATE / neutral_sum
        u_q *= scale
        m_q *= scale

    # V-invariant Dirichlet smoothing on recognized confusion matrix M_tilde (V x V)
    if num_variants == 1:
        m_tilde = np.array([[1.0]], dtype=np.float64)
    else:
        off_prior = DIRICHLET_OFF_TOTAL / (num_variants - 1)
        prior = np.full((num_variants, num_variants), off_prior, dtype=np.float64)
        np.fill_diagonal(prior, DIRICHLET_DIAG)
        smoothed = conf + prior
        m_tilde = smoothed / smoothed.sum(axis=1, keepdims=True)

    # Assemble M_q (V x (V + 2)): canonical cols scaled by (1 - u_q - m_q), constant AMBIG & UNREC cols
    rec_mass = 1.0 - u_q - m_q
    m_q_mat = np.empty((num_variants, num_variants + 2), dtype=np.float64)
    m_q_mat[:, :num_variants] = rec_mass * m_tilde
    m_q_mat[:, num_variants] = m_q
    m_q_mat[:, num_variants + 1] = u_q

    # Smoothed floored variant frequency prior f_q (stays strictly positive even if a variant has 0 counts)
    counts = np.bincount(valid_labels, minlength=num_variants).astype(np.float64)
    f_raw = (counts + FREQ_SMOOTHING_ALPHA) / (counts.sum() + FREQ_SMOOTHING_ALPHA * num_variants)
    floor_val = min(FREQ_FLOOR_BASE, 0.5 / num_variants)
    f_floored = np.maximum(f_raw, floor_val)
    f_q = f_floored / f_floored.sum()

    return MatcherChannelStats(
        M_q=m_q_mat,
        f_q=f_q,
        u_q=float(u_q),
        m_q=float(m_q),
        n_valid=n_valid,
        n_exact_hits=n_exact_hits,
        n_fuzzy_hits=n_fuzzy_hits,
        n_recognized_correct=n_rec_correct,
        n_ambig=n_ambig,
        n_unrec=n_unrec,
    )


def verify_channel_matrix(C_q: np.ndarray, num_variants: int, u_q: float, m_q: float) -> None:
    """Assert all mathematical invariants on a calibrated channel matrix C_q."""
    expected_shape = (num_variants, num_variants + 2)
    if C_q.shape != expected_shape:
        raise AssertionError(f"Expected shape {expected_shape}, got {C_q.shape}")
    if not np.all(np.isfinite(C_q)):
        raise AssertionError("Channel matrix contains NaN or Inf")
    if np.any(C_q < 0.0):
        raise AssertionError("Channel matrix contains negative entries")
    if np.any(C_q[:, :num_variants] <= 0.0):
        raise AssertionError("Canonical variant columns of C_q must be strictly positive")

    row_sums = C_q.sum(axis=1)
    if np.max(np.abs(row_sums - 1.0)) > PROB_TOL:
        raise AssertionError(f"Row sums deviate from 1.0: max err={np.max(np.abs(row_sums - 1.0))}")

    ambig_col = C_q[:, num_variants]
    unrec_col = C_q[:, num_variants + 1]
    if np.max(np.abs(ambig_col - m_q)) > PROB_TOL:
        raise AssertionError("AMBIG column is not constant m_q")
    if np.max(np.abs(unrec_col - u_q)) > PROB_TOL:
        raise AssertionError("UNREC column is not constant u_q")


def compose_channel_matrix(
    M_q: np.ndarray,
    f_q: np.ndarray,
    u_q: float,
    m_q: float,
    delta: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Compose B_q = (1 - delta) * I + delta * 1 f_q^T and C_q = B_q @ M_q."""
    if not (0.0 < delta < 1.0):
        raise ValueError(f"delta must lie in (0, 1), got {delta}")
    num_variants = M_q.shape[0]
    B_q = (1.0 - delta) * np.eye(num_variants, dtype=np.float64) + delta * np.broadcast_to(
        f_q[None, :], (num_variants, num_variants)
    )
    C_q = B_q @ M_q

    # Re-pin constant neutral columns and renormalize canonical columns to prevent float drift
    rec_mass = 1.0 - u_q - m_q
    canon = C_q[:, :num_variants]
    canon_sums = canon.sum(axis=1, keepdims=True)
    C_q[:, :num_variants] = canon * (rec_mass / canon_sums)
    C_q[:, num_variants] = m_q
    C_q[:, num_variants + 1] = u_q

    verify_channel_matrix(C_q, num_variants, u_q, m_q)
    return B_q, C_q
