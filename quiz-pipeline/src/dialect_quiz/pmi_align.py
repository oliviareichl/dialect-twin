"""Iterative Diagonal-Exclusive PMI-weighted phonetic alignment (Wieling, Margaretha & Nerbonne, 2012).

Reference:
  Wieling, M., Margaretha, E., & Nerbonne, J. (2012). Inducing a measure of phonetic similarity
  from pronunciation variation. Journal of Phonetics, 40(2), 307-314.
  DOI: 10.1016/j.wocn.2011.12.004
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
from rapidfuzz.distance import Levenshtein

GAP_TOKEN = "_GAP_"
MIN_NON_IDENTICAL_COST = 0.10
MAX_COST = 1.0
GERMAN_LETTERS = set("abcdefghijklmnopqrstuvwxyzäöüß")


@dataclass
class PmiAlignmentModel:
    """Learned character substitution and gap cost table induced from dialect variation pairs."""

    alphabet: list[str]
    costs: np.ndarray  # Shape (M+1, M+1), index M == GAP_TOKEN; symmetric, diag == 0.0
    default_cost: float = MAX_COST
    n_pairs_used: int = 0
    n_iterations: int = 0
    iteration_deltas: list[float] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.char_to_idx: dict[str, int] = {ch: i for i, ch in enumerate(self.alphabet)}
        self.gap_idx: int = len(self.alphabet)
        self._costs_list: list[list[float]] = self.costs.tolist()

    def distance(self, a: str, b: str) -> float:
        """Compute minimum weighted Needleman-Wunsch edit distance under the induced PMI costs."""
        if a == b:
            return 0.0
        len_a = len(a)
        len_b = len(b)
        if len_a == 0 and len_b == 0:
            return 0.0

        c_map = self.char_to_idx
        costs = self._costs_list
        gap_idx = self.gap_idx
        default_c = self.default_cost

        idx_a = [c_map.get(ch, -1) for ch in a]
        idx_b = [c_map.get(ch, -1) for ch in b]
        gap_a = [costs[ix][gap_idx] if ix >= 0 else default_c for ix in idx_a]
        gap_b = [costs[ix][gap_idx] if ix >= 0 else default_c for ix in idx_b]

        if len_a == 0:
            return float(sum(gap_b))
        if len_b == 0:
            return float(sum(gap_a))

        prev = [0.0] * (len_b + 1)
        for j in range(1, len_b + 1):
            prev[j] = prev[j - 1] + gap_b[j - 1]

        curr = [0.0] * (len_b + 1)
        for i in range(1, len_a + 1):
            ia = idx_a[i - 1]
            ch_a = a[i - 1]
            ga = gap_a[i - 1]
            row_a = costs[ia] if ia >= 0 else None
            curr[0] = prev[0] + ga
            for j in range(1, len_b + 1):
                if ch_a == b[j - 1]:
                    sub = 0.0
                elif row_a is not None and idx_b[j - 1] >= 0:
                    sub = row_a[idx_b[j - 1]]
                else:
                    sub = default_c

                del_c = prev[j] + ga
                ins_c = curr[j - 1] + gap_b[j - 1]
                sub_c = prev[j - 1] + sub
                if del_c <= ins_c and del_c <= sub_c:
                    curr[j] = del_c
                elif ins_c <= sub_c:
                    curr[j] = ins_c
                else:
                    curr[j] = sub_c
            prev, curr = curr, prev

        return float(prev[len_b])

    def normalized_similarity(self, a: str, b: str) -> float:
        """Return 1 - PMI_distance(a, b) / max(len(a), len(b)) clipped to [0, 1]."""
        max_len = max(len(a), len(b))
        if max_len == 0:
            return 0.0
        dist = self.distance(a, b)
        sim = 1.0 - (dist / max_len)
        return 0.0 if sim < 0.0 else (1.0 if sim > 1.0 else sim)

    def top_correspondences(self, top_k: int = 25) -> list[dict[str, object]]:
        """Return the `top_k` lowest-cost (highest-PMI) distinct sound/gap correspondences."""
        m = len(self.alphabet)
        entries: list[tuple[float, str, str]] = []
        for i in range(m):
            for j in range(i + 1, m + 1):
                sym_b = GAP_TOKEN if j == m else self.alphabet[j]
                entries.append((float(self.costs[i, j]), self.alphabet[i], sym_b))
        entries.sort(key=lambda x: (x[0], x[1], x[2]))
        return [
            {"a": a, "b": b, "cost": round(c, 4), "similarity": round(1.0 - c, 4)}
            for c, a, b in entries[:top_k]
        ]

    def to_bundle_dict(self) -> dict[str, object]:
        """Compact JSON serialization (~4 KB) for bit-for-bit TypeScript parity."""
        return {
            "alphabet": self.alphabet,
            "costs": [[round(float(v), 6) for v in row] for row in self.costs],
            "defaultCost": round(float(self.default_cost), 6),
        }

    @classmethod
    def from_bundle_dict(cls, data: dict[str, object]) -> PmiAlignmentModel:
        alphabet = [str(ch) for ch in data["alphabet"]]  # type: ignore[index]
        costs = np.asarray(data["costs"], dtype=np.float64)  # type: ignore[index]
        default_cost = float(data.get("defaultCost", MAX_COST))
        return cls(alphabet=alphabet, costs=costs, default_cost=default_cost)

    @classmethod
    def fit_from_corpus(
        cls,
        per_question_counts: list[Counter[str]],
        n_iters: int = 6,
        min_pair_sim: float = 0.45,
        max_pairs_per_question: int = 450,
        shrinkage_k: float = 15.0,
    ) -> PmiAlignmentModel:
        """Induce Austrian dialect character/gap costs strictly from training-fold spelling pairs.

        Uses Diagonal-Exclusive (DE) PMI updates per Wieling & Nerbonne (2012):
        - Alphabet restricted to observed German alphabetic letters (`a-z, ä, ö, ü, ß`) so rare
          punctuation/digits never pollute the PMI matrix.
        - Identical matches (x == y) are excluded from PMI estimation and pinned to cost 0.0.
        - Unobserved pairs receive maximum cost (1.0), and low-count pairs are shrunk smoothly
          toward neutral PMI via c / (c + shrinkage_k) to prevent rare-pair inflation.
        """
        char_counts: Counter[str] = Counter()
        for q_cnt in per_question_counts:
            for sp, freq in q_cnt.items():
                for ch in sp:
                    if ch in GERMAN_LETTERS:
                        char_counts[ch] += freq

        alphabet = sorted(ch for ch, cnt in char_counts.items() if cnt >= 10)
        if not alphabet:
            alphabet = sorted(char_counts.keys())
        m = len(alphabet)
        gap_idx = m
        c_map = {ch: i for i, ch in enumerate(alphabet)}

        encoded_pairs: list[tuple[list[int], list[int], float]] = []
        for q_cnt in per_question_counts:
            items = [(sp, freq) for sp, freq in q_cnt.most_common(110) if len(sp) >= 2]
            q_pairs: list[tuple[float, str, str]] = []
            for i in range(len(items)):
                sa, fa = items[i]
                len_a = len(sa)
                for j in range(i + 1, len(items)):
                    sb, fb = items[j]
                    max_l = max(len_a, len(sb))
                    if abs(len_a - len(sb)) > max_l * (1.0 - min_pair_sim):
                        continue
                    sim = 1.0 - (Levenshtein.distance(sa, sb) / max_l)
                    if sim >= min_pair_sim:
                        weight = math.log1p(min(fa, fb))
                        q_pairs.append((weight, sa, sb))
            q_pairs.sort(key=lambda x: (-x[0], x[1], x[2]))
            for weight, sa, sb in q_pairs[:max_pairs_per_question]:
                ia = [c_map[ch] for ch in sa if ch in c_map]
                ib = [c_map[ch] for ch in sb if ch in c_map]
                if ia and ib and ia != ib:
                    encoded_pairs.append((ia, ib, weight))

        costs = np.ones((m + 1, m + 1), dtype=np.float64)
        np.fill_diagonal(costs, 0.0)

        if not encoded_pairs or m < 2:
            return cls(alphabet=alphabet, costs=costs, n_pairs_used=len(encoded_pairs), n_iterations=0)

        deltas: list[float] = []
        eff_shrink = min(shrinkage_k, max(1.0, len(encoded_pairs) * 0.002))

        for _ in range(n_iters):
            costs_list = costs.tolist()
            pair_counts = np.zeros((m + 1, m + 1), dtype=np.float64)

            for ia, ib, weight in encoded_pairs:
                la = len(ia)
                lb = len(ib)
                dp = [[0.0] * (lb + 1) for _ in range(la + 1)]
                bp = [[0] * (lb + 1) for _ in range(la + 1)]

                for i in range(1, la + 1):
                    dp[i][0] = dp[i - 1][0] + costs_list[ia[i - 1]][gap_idx]
                    bp[i][0] = 1
                for j in range(1, lb + 1):
                    dp[0][j] = dp[0][j - 1] + costs_list[ib[j - 1]][gap_idx]
                    bp[0][j] = 2

                for i in range(1, la + 1):
                    ai = ia[i - 1]
                    row_a = costs_list[ai]
                    ga = row_a[gap_idx]
                    dp_prev = dp[i - 1]
                    dp_curr = dp[i]
                    bp_curr = bp[i]
                    for j in range(1, lb + 1):
                        bj = ib[j - 1]
                        sub_c = dp_prev[j - 1] + row_a[bj]
                        del_c = dp_prev[j] + ga
                        ins_c = dp_curr[j - 1] + costs_list[bj][gap_idx]
                        if sub_c <= del_c and sub_c <= ins_c:
                            dp_curr[j] = sub_c
                            bp_curr[j] = 0
                        elif del_c <= ins_c:
                            dp_curr[j] = del_c
                            bp_curr[j] = 1
                        else:
                            dp_curr[j] = ins_c
                            bp_curr[j] = 2

                i, j = la, lb
                while i > 0 or j > 0:
                    move = bp[i][j]
                    if move == 0:
                        x, y = ia[i - 1], ib[j - 1]
                        if x != y:
                            pair_counts[x, y] += weight
                            pair_counts[y, x] += weight
                        i -= 1
                        j -= 1
                    elif move == 1:
                        x = ia[i - 1]
                        pair_counts[x, gap_idx] += weight
                        pair_counts[gap_idx, x] += weight
                        i -= 1
                    else:
                        y = ib[j - 1]
                        pair_counts[y, gap_idx] += weight
                        pair_counts[gap_idx, y] += weight
                        j -= 1

            total = float(pair_counts.sum())
            if total <= 0.0:
                break

            p_xy = pair_counts / total
            p_x = p_xy.sum(axis=1)
            denom = np.outer(p_x, p_x)

            # Compute empirical-Bayes shrunk Positive/Signed PMI strictly on observed non-identical pairs
            off_mask = ~np.eye(m + 1, dtype=bool)
            obs_mask = off_mask & (pair_counts > 0.0) & (denom > 1e-18)
            raw_pmi = np.zeros((m + 1, m + 1), dtype=np.float64)
            raw_pmi[obs_mask] = np.log2(p_xy[obs_mask] / denom[obs_mask])

            # Shrink small-count estimates toward 0 so sparse pairs cannot hijack pmi_max
            shrink_factor = pair_counts / (pair_counts + eff_shrink)
            shrunk_pmi = np.where(obs_mask, raw_pmi * shrink_factor, 0.0)

            obs_vals = shrunk_pmi[obs_mask]
            if obs_vals.size == 0:
                break
            pmi_min = float(min(0.0, float(obs_vals.min())))
            pmi_max = float(obs_vals.max())

            # Unobserved pairs stay strictly at MAX_COST (1.0)
            new_costs = np.ones((m + 1, m + 1), dtype=np.float64)
            if pmi_max > pmi_min + 1e-12:
                scaled = (pmi_max - shrunk_pmi) / (pmi_max - pmi_min)
                mapped = MIN_NON_IDENTICAL_COST + (MAX_COST - MIN_NON_IDENTICAL_COST) * scaled
                new_costs[obs_mask] = np.clip(mapped[obs_mask], MIN_NON_IDENTICAL_COST, MAX_COST)

            new_costs = 0.5 * (new_costs + new_costs.T)
            np.fill_diagonal(new_costs, 0.0)

            max_delta = float(np.max(np.abs(new_costs - costs)))
            deltas.append(round(max_delta, 6))
            costs = new_costs
            if max_delta < 1e-4:
                break

        return cls(
            alphabet=alphabet,
            costs=costs,
            default_cost=MAX_COST,
            n_pairs_used=len(encoded_pairs),
            n_iterations=len(deltas),
            iteration_deltas=deltas,
        )
