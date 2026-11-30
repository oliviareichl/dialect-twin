"""Reference Bayesian adaptive quiz engine (neutral-NA update, O(N+VK) EIG, stopping rules)."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .constants import (
    INSUFFICIENT_ENTROPY_REDUCTION,
    LOW_MARGINAL_IG_BITS,
    MAX_STEPS,
    MIN_EARLY_STOP_RECOGNIZED,
    MIN_EARLY_STOP_STEPS,
    NA_CODE,
    PROB_TOL,
    REGION_CONVERGED_MAX_ENTROPY,
    REGION_CONVERGED_MAX_IG,
    REGION_CONVERGED_MIN_STEPS,
    TWIN_CONVERGED_RATIO,
    TWIN_CONVERGED_TOP_PROB,
    fnv1a_32,
    xlog2,
)


def precompute_row_entropies(C_q: np.ndarray) -> np.ndarray:
    """Precompute H(C_q[v, :]) in bits for each row v."""
    V, K = C_q.shape
    ent = np.zeros(V, dtype=np.float64)
    for v in range(V):
        s = 0.0
        for y in range(K):
            s -= xlog2(float(C_q[v, y]))
        ent[v] = s
    return ent


def entropy_bits(probs: np.ndarray) -> float:
    """Compute Shannon entropy H(p) in bits using xlog2 guard."""
    total = 0.0
    for val in probs:
        total -= xlog2(float(val))
    return total


def update_posterior(
    p: np.ndarray,
    x_col: np.ndarray,
    C_q: np.ndarray,
    y: int,
) -> tuple[np.ndarray, bool]:
    """Perform exact neutral-NA Bayesian update.

    Returns (updated_p, was_recognized_update).
    - AMBIG (V) or UNREC (V+1) -> bit-for-bit no-op.
    - NA participants (x_col == 255) preserve exact pre-update probability p[i].
    """
    V = C_q.shape[0]
    if y >= V or y < 0:
        return (p.copy(), False)

    answered_mask = x_col != NA_CODE
    W_ans = float(p[answered_mask].sum())
    if W_ans <= PROB_TOL:
        return (p.copy(), False)

    col_L = C_q[:, y]
    ans_variants = x_col[answered_mask]
    lik_ans = col_L[ans_variants]
    weighted_lik = p[answered_mask] * lik_ans
    L_ans_sum = float(weighted_lik.sum())
    L_ans_bar = L_ans_sum / W_ans

    if L_ans_bar <= PROB_TOL or L_ans_sum <= PROB_TOL:
        return (p.copy(), False)

    # Exact neutral-NA update: rescale answered subset back to W_ans, leave NA untouched
    p_next = p.copy()
    p_next[answered_mask] = weighted_lik * (W_ans / L_ans_sum)
    total = float(p_next.sum())
    if abs(total - 1.0) > 1e-14:
        p_next /= total
    return (p_next, True)


def expected_ig(
    p: np.ndarray,
    x_col: np.ndarray,
    C_q: np.ndarray,
    row_entropy_q: np.ndarray,
) -> float:
    """Compute exact Expected Information Gain in O(N + V*K) time."""
    V = C_q.shape[0]
    if V <= 1:
        return 0.0

    answered_mask = x_col != NA_CODE
    if not np.any(answered_mask):
        return 0.0

    W = np.bincount(x_col[answered_mask], weights=p[answered_mask], minlength=V)
    W_ans = float(W.sum())
    if W_ans <= PROB_TOL:
        return 0.0

    pi = W / W_ans
    q_bar = pi @ C_q
    H_q = 0.0
    for val in q_bar:
        H_q -= xlog2(float(val))
    H_cond = float(pi @ row_entropy_q)
    return max(0.0, W_ans * (H_q - H_cond))


def compute_regional_distribution(
    p: np.ndarray,
    bundeslaender: list[str],
) -> dict[str, float]:
    """Aggregate posterior probability mass by Bundesland."""
    dist: dict[str, float] = {}
    for prob, region in zip(p, bundeslaender):
        dist[region] = dist.get(region, 0.0) + float(prob)
    return dict(sorted(dist.items()))


def compute_regional_lift(
    posterior_dist: dict[str, float],
    prior_dist: dict[str, float],
) -> dict[str, float]:
    """Compute regional lift P(r) / P_prior(r) for regions with positive prior share."""
    lift: dict[str, float] = {}
    for region, prior in prior_dist.items():
        if prior > PROB_TOL:
            lift[region] = posterior_dist.get(region, 0.0) / prior
    return lift


def tied_top_indices(p: np.ndarray, tol: float = PROB_TOL) -> list[int]:
    """Return all candidate indices within `tol` of max(p)."""
    if p.size == 0:
        return []
    max_p = float(p.max())
    return [i for i, val in enumerate(p) if (max_p - float(val)) <= tol]


def rank_live_top_twins(
    p: np.ndarray,
    answered_counts: list[int],
    anon_codes: list[str],
    answers_sig: str,
    top_k: int = 3,
    tol: float = PROB_TOL,
) -> list[int]:
    """Sort candidates by probability descending with deterministic tie-breaking within `tol`.

    Disjoint tie groups relative to each group's highest probability are ordered by:
    1) answered_count descending
    2) fnv1a_32(f"{answers_sig}|{anon_code}") ascending
    3) anon_code ascending
    """
    n = len(p)
    if n == 0:
        return []

    order = sorted(range(n), key=lambda i: -float(p[i]))
    ranked: list[int] = []
    idx = 0
    while idx < n and len(ranked) < top_k:
        anchor_p = float(p[order[idx]])
        group = [order[idx]]
        idx += 1
        while idx < n and (anchor_p - float(p[order[idx]])) <= tol:
            group.append(order[idx])
            idx += 1
        group.sort(
            key=lambda i: (
                -answered_counts[i],
                fnv1a_32(f"{answers_sig}|{anon_codes[i]}"),
                anon_codes[i],
            )
        )
        ranked.extend(group)
    return ranked[:top_k]


@dataclass(frozen=True)
class StopDecision:
    should_stop: bool
    stop_reason: str | None
    insufficient_data: bool
    entropy_reduction: float
    regional_entropy: float


def evaluate_stopping(
    p: np.ndarray,
    steps: int,
    recognized_count: int,
    has_unasked: bool,
    max_ig: float,
    regional_dist: dict[str, float],
    max_steps: int = MAX_STEPS,
) -> StopDecision:
    """Evaluate terminal quiz stopping rules and global insufficient_signal override."""
    n = len(p)
    max_ent = math.log2(n) if n > 1 else 1.0
    h_t = entropy_bits(p)
    entropy_reduction = max(0.0, 1.0 - (h_t / max_ent)) if max_ent > 0 else 0.0
    reg_probs = np.array(list(regional_dist.values()), dtype=np.float64)
    regional_entropy = entropy_bits(reg_probs)

    # Top-2 actual probabilities before tie-breaking
    if n >= 2:
        part = np.partition(p, -2)
        top_prob = float(part[-1])
        runner_up = float(part[-2])
    elif n == 1:
        top_prob = float(p[0])
        runner_up = 0.0
    else:
        top_prob = 0.0
        runner_up = 0.0

    reason: str | None = None
    if steps >= max_steps:
        reason = "max_steps"
    elif not has_unasked:
        reason = "no_more_questions"
    elif steps >= MIN_EARLY_STOP_STEPS and recognized_count >= MIN_EARLY_STOP_RECOGNIZED:
        if max_ig < LOW_MARGINAL_IG_BITS:
            reason = "low_marginal_ig"
        elif top_prob >= TWIN_CONVERGED_TOP_PROB and top_prob >= TWIN_CONVERGED_RATIO * runner_up:
            reason = "twin_converged"
        elif (
            steps >= REGION_CONVERGED_MIN_STEPS
            and regional_entropy <= REGION_CONVERGED_MAX_ENTROPY
            and max_ig < REGION_CONVERGED_MAX_IG
        ):
            reason = "region_converged"

    if reason is None:
        return StopDecision(
            should_stop=False,
            stop_reason=None,
            insufficient_data=False,
            entropy_reduction=entropy_reduction,
            regional_entropy=regional_entropy,
        )

    # Global precedence override on EVERY terminal path
    if recognized_count == 0 or entropy_reduction < INSUFFICIENT_ENTROPY_REDUCTION:
        return StopDecision(
            should_stop=True,
            stop_reason="insufficient_signal",
            insufficient_data=True,
            entropy_reduction=entropy_reduction,
            regional_entropy=regional_entropy,
        )

    return StopDecision(
        should_stop=True,
        stop_reason=reason,
        insufficient_data=False,
        entropy_reduction=entropy_reduction,
        regional_entropy=regional_entropy,
    )
