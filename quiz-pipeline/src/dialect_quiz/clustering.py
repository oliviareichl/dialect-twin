"""Fine-grained blended-similarity clustering and similarity-sensitive diversity metrics."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass

import numpy as np
from sklearn.cluster import AgglomerativeClustering

from .constants import DEFAULT_CLUSTER_THRESHOLD, NA_CODE
from .text_matcher import (
    blended_similarity,
    koelner_phonetik,
    split_normalized_segments,
)


@dataclass
class ClusteredQuestion:
    question_id: str
    variants: list[str]  # Display labels (highest-frequency spelling in each cluster)
    cluster_members: list[list[tuple[str, int]]]  # Per-cluster (norm_spelling, freq)
    spelling_to_variant: dict[str, int]  # Normalized single-segment spelling -> variant_idx
    variant_codes: np.ndarray  # Shape (N,), uint8 with NA_CODE=255 for missing/multi-cluster
    # Exploratory pairwise-similarity diversity metrics (Leinster-Cobbold & Rao)
    rao_quadratic_entropy: float
    lc_diversity_q1: float
    lc_diversity_q2: float
    cluster_shannon_entropy: float
    n_answered_single: int
    n_multi_conflict: int
    n_unassigned_tail: int


def compute_pairwise_similarity_matrix(spellings: list[str]) -> np.ndarray:
    """Compute symmetric |U| x |U| blended orthographic + Kölner Phonetik similarity matrix."""
    m = len(spellings)
    sim = np.ones((m, m), dtype=np.float64)
    if m <= 1:
        return sim
    phons = [koelner_phonetik(s) for s in spellings]
    for i in range(m):
        si = spellings[i]
        pi = phons[i]
        for j in range(i + 1, m):
            val = blended_similarity(si, spellings[j], pi, phons[j])
            sim[i, j] = val
            sim[j, i] = val
    return sim


def compute_similarity_diversity(sim_matrix: np.ndarray, counts: np.ndarray) -> tuple[float, float, float]:
    """Compute Rao's Quadratic Entropy and Leinster-Cobbold effective diversities (q=1, q=2).

    References:
      - Rao (1982), Theoretical Population Biology 21(1), 24-43.
      - Leinster & Cobbold (2012), Ecology 93(3), 477-489 (DOI: 10.1890/10-2402.1).
    """
    total = float(counts.sum())
    if total <= 0.0 or sim_matrix.shape[0] == 0:
        return (0.0, 0.0, 0.0)
    pi = counts.astype(np.float64) / total
    z_pi = sim_matrix @ pi  # Expected similarity to a random observation (ordinariness)
    z_pi = np.clip(z_pi, 1e-15, 1.0)
    # Rao's quadratic entropy = sum_{i,j} pi_i pi_j (1 - S_ij) = 1 - pi @ (S @ pi)
    rao = float(max(0.0, 1.0 - float(pi @ z_pi)))
    # Leinster-Cobbold effective diversity of order q=1 (similarity-sensitive exp Shannon entropy)
    lc_q1 = float(math.exp(-float(np.sum(pi * np.log(z_pi)))))
    # Leinster-Cobbold effective diversity of order q=2 (similarity-sensitive inverse Simpson)
    lc_q2 = float(1.0 / max(1e-15, float(pi @ z_pi)))
    return (rao, lc_q1, lc_q2)


def cluster_question_answers(
    question_id: str,
    model_answers: list[str],
    train_indices: list[int] | None = None,
    distance_threshold: float = DEFAULT_CLUSTER_THRESHOLD,
    min_cluster_support: int = 3,
    tail_attach_threshold: float = 0.65,
    max_variants: int = 80,
    manual_merges: dict[str, str] | None = None,
) -> ClusteredQuestion:
    """Cluster dialectal spellings for one question using fine-grained blended-similarity clustering.

    If `train_indices` is provided (e.g. inside CV), cluster boundaries and variant IDs are
    fitted ONLY on `train_indices` (zero leakage), and all rows are then projected onto those
    clusters (or left NA if they are unseen/distant singletons in a held-out fold).
    """
    n_total = len(model_answers)
    fit_idx = list(range(n_total)) if train_indices is None else list(train_indices)

    # 1. Count single-segment normalized forms on fit_idx
    freq: Counter[str] = Counter()
    display_case_counts: dict[str, Counter[str]] = defaultdict(Counter)

    for i in fit_idx:
        raw = model_answers[i]
        segs = split_normalized_segments(raw)
        if len(segs) == 1:
            norm = segs[0]
            freq[norm] += 1
            # Keep original casing for nicest display label
            raw_clean = raw.strip().strip(".,!?;:\"'()[]")
            if raw_clean:
                display_case_counts[norm][raw_clean] += 1

    unique_spellings = sorted(freq.keys())
    if not unique_spellings:
        return ClusteredQuestion(
            question_id=question_id,
            variants=[],
            cluster_members=[],
            spelling_to_variant={},
            variant_codes=np.full(n_total, NA_CODE, dtype=np.uint8),
            rao_quadratic_entropy=0.0,
            lc_diversity_q1=0.0,
            lc_diversity_q2=0.0,
            cluster_shannon_entropy=0.0,
            n_answered_single=0,
            n_multi_conflict=0,
            n_unassigned_tail=0,
        )

    counts_arr = np.array([freq[s] for s in unique_spellings], dtype=np.float64)
    sim_matrix = compute_pairwise_similarity_matrix(unique_spellings)
    rao, lc_q1, lc_q2 = compute_similarity_diversity(sim_matrix, counts_arr)

    # 2. Average-linkage agglomerative clustering on dissimilarity D = 1 - S
    if len(unique_spellings) == 1:
        raw_labels = np.array([0], dtype=int)
    else:
        dist_matrix = np.clip(1.0 - sim_matrix, 0.0, 1.0)
        np.fill_diagonal(dist_matrix, 0.0)
        clusterer = AgglomerativeClustering(
            n_clusters=None,
            metric="precomputed",
            linkage="average",
            distance_threshold=distance_threshold,
            compute_full_tree=True,
        )
        raw_labels = clusterer.fit_predict(dist_matrix)

    # 3. Group spellings by cluster ID and sort clusters by total participant support descending
    groups: dict[int, list[str]] = defaultdict(list)
    for sp, cid in zip(unique_spellings, raw_labels):
        groups[int(cid)].append(sp)

    # Optional manual merge overrides (maps normalized spelling -> target canonical spelling)
    if manual_merges:
        spelling_to_cid = {sp: int(cid) for sp, cid in zip(unique_spellings, raw_labels)}
        for src_sp, dst_sp in manual_merges.items():
            if src_sp in spelling_to_cid and dst_sp in spelling_to_cid:
                src_c = spelling_to_cid[src_sp]
                dst_c = spelling_to_cid[dst_sp]
                if src_c != dst_c:
                    groups[dst_c].extend(groups.pop(src_c, []))
                    for member in groups[dst_c]:
                        spelling_to_cid[member] = dst_c

    scored_groups = []
    for members in groups.values():
        total_sup = sum(freq[m] for m in members)
        sorted_members = sorted(members, key=lambda m: (-freq[m], m))
        scored_groups.append((total_sup, sorted_members))
    scored_groups.sort(key=lambda item: (-item[0], item[1][0]))

    # Keep clusters with >= min_cluster_support (up to max_variants), ensure at least top 2 if available
    retained = [g for g in scored_groups if g[0] >= min_cluster_support][:max_variants]
    if len(retained) < min(2, len(scored_groups)):
        retained = scored_groups[: min(2, len(scored_groups))]

    # Map retained clusters to variant indices 0..V-1
    spelling_to_variant: dict[str, int] = {}
    variants: list[str] = []
    cluster_members: list[list[tuple[str, int]]] = []
    rep_spellings: list[tuple[str, str]] = []  # (norm_rep, phon_rep)

    for v_idx, (_, members) in enumerate(retained):
        top_norm = members[0]
        # Prefer the most common capitalized/original spelling for user-facing display
        best_display = (
            display_case_counts[top_norm].most_common(1)[0][0]
            if display_case_counts[top_norm]
            else top_norm
        )
        variants.append(best_display)
        cluster_members.append([(m, freq[m]) for m in members])
        rep_spellings.append((top_norm, koelner_phonetik(top_norm)))
        for m in members:
            spelling_to_variant[m] = v_idx

    # 4. Attach close tail spellings (count < min_cluster_support) if very similar to a retained cluster
    spelling_idx_map = {sp: idx for idx, sp in enumerate(unique_spellings)}
    retained_member_indices = [
        [spelling_idx_map[m] for m, _ in members] for members in cluster_members
    ]

    for _, members in scored_groups[len(retained) :]:
        for sp in members:
            s_idx = spelling_idx_map[sp]
            best_v = -1
            best_sim = -1.0
            for v_idx, r_idxs in enumerate(retained_member_indices):
                # Max similarity to any member of retained cluster v_idx
                c_sim = float(sim_matrix[s_idx, r_idxs].max())
                if c_sim > best_sim:
                    best_sim = c_sim
                    best_v = v_idx
            if best_v >= 0 and best_sim >= tail_attach_threshold:
                spelling_to_variant[sp] = best_v
                cluster_members[best_v].append((sp, freq[sp]))

    # 5. Assign variant codes for ALL n_total rows
    variant_codes = np.full(n_total, NA_CODE, dtype=np.uint8)
    n_answered_single = 0
    n_multi_conflict = 0
    n_unassigned_tail = 0

    for i, raw in enumerate(model_answers):
        segs = split_normalized_segments(raw)
        if not segs:
            continue
        if len(segs) == 1:
            n_answered_single += 1
            v = spelling_to_variant.get(segs[0])
            if v is not None:
                variant_codes[i] = v
            else:
                # For held-out rows not seen during fit, check close similarity to retained representatives
                if train_indices is not None:
                    sp = segs[0]
                    sp_phon = koelner_phonetik(sp)
                    best_v = -1
                    best_sim = -1.0
                    for v_idx, (rep_s, rep_p) in enumerate(rep_spellings):
                        sc = blended_similarity(sp, rep_s, sp_phon, rep_p)
                        if sc > best_sim:
                            best_sim = sc
                            best_v = v_idx
                    if best_v >= 0 and best_sim >= tail_attach_threshold:
                        variant_codes[i] = best_v
                    else:
                        n_unassigned_tail += 1
                else:
                    n_unassigned_tail += 1
        else:
            # Multi-answer survey response: only assign if all segments agree on the same cluster
            mapped = {spelling_to_variant.get(seg) for seg in segs}
            if len(mapped) == 1 and None not in mapped:
                variant_codes[i] = next(iter(mapped))
            else:
                n_multi_conflict += 1

    # Cluster Shannon entropy on fit_idx
    fit_codes = variant_codes[fit_idx]
    valid_fit = fit_codes[fit_codes != NA_CODE]
    if valid_fit.size > 0:
        v_counts = np.bincount(valid_fit, minlength=len(variants)).astype(np.float64)
        probs = v_counts / v_counts.sum()
        cluster_entropy = float(-sum(p * math.log2(p) for p in probs if p > 1e-15))
    else:
        cluster_entropy = 0.0

    return ClusteredQuestion(
        question_id=question_id,
        variants=variants,
        cluster_members=cluster_members,
        spelling_to_variant=spelling_to_variant,
        variant_codes=variant_codes,
        rao_quadratic_entropy=rao,
        lc_diversity_q1=lc_q1,
        lc_diversity_q2=lc_q2,
        cluster_shannon_entropy=cluster_entropy,
        n_answered_single=n_answered_single,
        n_multi_conflict=n_multi_conflict,
        n_unassigned_tail=n_unassigned_tail,
    )
