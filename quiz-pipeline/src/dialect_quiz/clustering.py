"""Fast dendrogram-based per-question tau clustering & similarity-sensitive diversity metrics."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform
from sklearn.metrics import adjusted_mutual_info_score, silhouette_samples

from .constants import DEFAULT_CLUSTER_THRESHOLD, DEFAULT_TAU_CANDIDATES, NA_CODE
from .text_matcher import (
    SimilarityConfig,
    blended_similarity,
    koelner_phonetik,
    split_normalized_segments,
)


@dataclass
class PrecomputedDendrogram:
    """Reusable per-question similarity matrix + average-linkage tree for instant multi-tau cuts."""

    question_id: str
    unique_spellings: list[str]
    freq: Counter[str]
    display_case_counts: dict[str, Counter[str]]
    sim_matrix: np.ndarray
    dist_matrix: np.ndarray
    linkage_matrix: np.ndarray | None
    rao_quadratic_entropy: float
    lc_diversity_q1: float
    lc_diversity_q2: float
    # Pre-split single/multi segments for all N rows so cutting never re-splits text
    row_segments: list[list[str]]
    fit_indices: list[int]
    is_partial_fit: bool


@dataclass
class ClusteredQuestion:
    question_id: str
    variants: list[str]
    cluster_members: list[list[tuple[str, int]]]
    spelling_to_variant: dict[str, int]
    variant_codes: np.ndarray
    rao_quadratic_entropy: float
    lc_diversity_q1: float
    lc_diversity_q2: float
    cluster_shannon_entropy: float
    n_answered_single: int
    n_multi_conflict: int
    n_unassigned_tail: int
    selected_tau: float = DEFAULT_CLUSTER_THRESHOLD
    train_ami_region: float = 0.0
    train_weighted_silhouette: float = 0.0


def compute_pairwise_similarity_matrix(
    spellings: list[str],
    sim_config: SimilarityConfig | None = None,
) -> np.ndarray:
    """Compute symmetric |U| x |U| similarity matrix (Levenshtein + Kölner Phonetik + optional PMI)."""
    m = len(spellings)
    sim = np.ones((m, m), dtype=np.float64)
    if m <= 1:
        return sim
    cfg = sim_config if sim_config is not None else SimilarityConfig()
    phons = [koelner_phonetik(s) for s in spellings] if cfg.phon_weight > 0.0 else [""] * m
    for i in range(m):
        si = spellings[i]
        pi = phons[i]
        for j in range(i + 1, m):
            val = blended_similarity(si, spellings[j], pi, phons[j], sim_config=cfg)
            sim[i, j] = val
            sim[j, i] = val
    return sim


def compute_similarity_diversity(sim_matrix: np.ndarray, counts: np.ndarray) -> tuple[float, float, float]:
    """Compute Rao's Quadratic Entropy and Leinster-Cobbold effective diversities (q=1, q=2)."""
    total = float(counts.sum())
    if total <= 0.0 or sim_matrix.shape[0] == 0:
        return (0.0, 0.0, 0.0)
    pi = counts.astype(np.float64) / total
    z_pi = np.clip(sim_matrix @ pi, 1e-15, 1.0)
    rao = float(max(0.0, 1.0 - float(pi @ z_pi)))
    lc_q1 = float(math.exp(-float(np.sum(pi * np.log(z_pi)))))
    lc_q2 = float(1.0 / max(1e-15, float(pi @ z_pi)))
    return (rao, lc_q1, lc_q2)


def precompute_question_dendrogram(
    question_id: str,
    model_answers: list[str],
    train_indices: list[int] | None = None,
    sim_config: SimilarityConfig | None = None,
) -> PrecomputedDendrogram:
    """Compute pairwise similarity matrix and average-linkage dendrogram ONCE on `train_indices`."""
    n_total = len(model_answers)
    is_partial = train_indices is not None
    fit_idx = list(range(n_total)) if train_indices is None else list(train_indices)

    row_segments = [split_normalized_segments(raw) for raw in model_answers]
    freq: Counter[str] = Counter()
    display_case_counts: dict[str, Counter[str]] = defaultdict(Counter)

    for i in fit_idx:
        segs = row_segments[i]
        if len(segs) == 1:
            norm = segs[0]
            freq[norm] += 1
            raw_clean = model_answers[i].strip().strip(".,!?;:\"'()[]")
            if raw_clean:
                display_case_counts[norm][raw_clean] += 1

    unique_spellings = sorted(freq.keys())
    if not unique_spellings:
        empty = np.zeros((0, 0), dtype=np.float64)
        return PrecomputedDendrogram(
            question_id=question_id,
            unique_spellings=[],
            freq=freq,
            display_case_counts=display_case_counts,
            sim_matrix=empty,
            dist_matrix=empty,
            linkage_matrix=None,
            rao_quadratic_entropy=0.0,
            lc_diversity_q1=0.0,
            lc_diversity_q2=0.0,
            row_segments=row_segments,
            fit_indices=fit_idx,
            is_partial_fit=is_partial,
        )

    counts_arr = np.array([freq[s] for s in unique_spellings], dtype=np.float64)
    sim_matrix = compute_pairwise_similarity_matrix(unique_spellings, sim_config=sim_config)
    rao, lc_q1, lc_q2 = compute_similarity_diversity(sim_matrix, counts_arr)

    dist_matrix = np.clip(1.0 - sim_matrix, 0.0, 1.0)
    np.fill_diagonal(dist_matrix, 0.0)
    dist_matrix = 0.5 * (dist_matrix + dist_matrix.T)

    if len(unique_spellings) == 1:
        z_mat = None
    else:
        condensed = squareform(dist_matrix, checks=False)
        z_mat = linkage(condensed, method="average")

    return PrecomputedDendrogram(
        question_id=question_id,
        unique_spellings=unique_spellings,
        freq=freq,
        display_case_counts=display_case_counts,
        sim_matrix=sim_matrix,
        dist_matrix=dist_matrix,
        linkage_matrix=z_mat,
        rao_quadratic_entropy=rao,
        lc_diversity_q1=lc_q1,
        lc_diversity_q2=lc_q2,
        row_segments=row_segments,
        fit_indices=fit_idx,
        is_partial_fit=is_partial,
    )


def cut_dendrogram(
    dendro: PrecomputedDendrogram,
    distance_threshold: float = DEFAULT_CLUSTER_THRESHOLD,
    min_cluster_support: int = 3,
    tail_attach_threshold: float = 0.65,
    max_variants: int = 80,
    manual_merges: dict[str, str] | None = None,
    sim_config: SimilarityConfig | None = None,
    regions: np.ndarray | None = None,
) -> ClusteredQuestion:
    """Cut a precomputed dendrogram at `distance_threshold` in microseconds."""
    n_total = len(dendro.row_segments)
    unique_spellings = dendro.unique_spellings
    if not unique_spellings:
        return ClusteredQuestion(
            question_id=dendro.question_id,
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
            selected_tau=distance_threshold,
        )

    if dendro.linkage_matrix is None:
        raw_labels = np.array([1], dtype=int)
    else:
        raw_labels = fcluster(dendro.linkage_matrix, t=distance_threshold, criterion="distance")

    groups: dict[int, list[str]] = defaultdict(list)
    for sp, cid in zip(unique_spellings, raw_labels):
        groups[int(cid)].append(sp)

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

    freq = dendro.freq
    scored_groups = []
    for members in groups.values():
        total_sup = sum(freq[m] for m in members)
        sorted_members = sorted(members, key=lambda m: (-freq[m], m))
        scored_groups.append((total_sup, sorted_members))
    scored_groups.sort(key=lambda item: (-item[0], item[1][0]))

    retained = [g for g in scored_groups if g[0] >= min_cluster_support][:max_variants]
    if len(retained) < min(2, len(scored_groups)):
        retained = scored_groups[: min(2, len(scored_groups))]

    spelling_to_variant: dict[str, int] = {}
    variants: list[str] = []
    cluster_members: list[list[tuple[str, int]]] = []
    rep_spellings: list[tuple[str, str]] = []

    for v_idx, (_, members) in enumerate(retained):
        top_norm = members[0]
        dcc = dendro.display_case_counts[top_norm]
        best_display = dcc.most_common(1)[0][0] if dcc else top_norm
        variants.append(best_display)
        cluster_members.append([(m, freq[m]) for m in members])
        rep_spellings.append((top_norm, koelner_phonetik(top_norm)))
        for m in members:
            spelling_to_variant[m] = v_idx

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
                c_sim = float(dendro.sim_matrix[s_idx, r_idxs].max())
                if c_sim > best_sim:
                    best_sim = c_sim
                    best_v = v_idx
            if best_v >= 0 and best_sim >= tail_attach_threshold:
                spelling_to_variant[sp] = best_v
                cluster_members[best_v].append((sp, freq[sp]))

    variant_codes = np.full(n_total, NA_CODE, dtype=np.uint8)
    n_answered_single = 0
    n_multi_conflict = 0
    n_unassigned_tail = 0
    cfg = sim_config if sim_config is not None else SimilarityConfig()

    for i, segs in enumerate(dendro.row_segments):
        if not segs:
            continue
        if len(segs) == 1:
            n_answered_single += 1
            v = spelling_to_variant.get(segs[0])
            if v is not None:
                variant_codes[i] = v
            elif dendro.is_partial_fit:
                sp = segs[0]
                sp_phon = koelner_phonetik(sp) if cfg.phon_weight > 0.0 else ""
                best_v = -1
                best_sim = -1.0
                for v_idx, (rep_s, rep_p) in enumerate(rep_spellings):
                    sc = blended_similarity(sp, rep_s, sp_phon, rep_p, sim_config=cfg)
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
            mapped = {spelling_to_variant.get(seg) for seg in segs}
            if len(mapped) == 1 and None not in mapped:
                variant_codes[i] = next(iter(mapped))
            else:
                n_multi_conflict += 1

    fit_idx = dendro.fit_indices
    fit_codes = variant_codes[fit_idx]
    valid_fit = fit_codes[fit_codes != NA_CODE]
    if valid_fit.size > 0:
        v_counts = np.bincount(valid_fit, minlength=len(variants)).astype(np.float64)
        probs = v_counts / v_counts.sum()
        cluster_entropy = float(-sum(p * math.log2(p) for p in probs if p > 1e-15))
    else:
        cluster_entropy = 0.0

    # Training-fold regional AMI and frequency-weighted Silhouette (for per-question tau selection)
    train_ami = 0.0
    if regions is not None and len(variants) >= 2:
        fit_regions = regions[fit_idx]
        reg_mask = (fit_codes != NA_CODE) & (fit_regions != "Unbekannt")
        if int(reg_mask.sum()) > 10:
            train_ami = float(
                adjusted_mutual_info_score(
                    fit_codes[reg_mask], fit_regions[reg_mask], average_method="arithmetic"
                )
            )

    train_wsil = 0.0
    assigned_indices = [spelling_idx_map[sp] for sp in spelling_to_variant.keys()]
    if len(assigned_indices) > len(variants) >= 2:
        sub_dist = dendro.dist_matrix[np.ix_(assigned_indices, assigned_indices)]
        sub_labels = np.array(
            [spelling_to_variant[unique_spellings[idx]] for idx in assigned_indices], dtype=int
        )
        sub_weights = np.array(
            [freq[unique_spellings[idx]] for idx in assigned_indices], dtype=np.float64
        )
        try:
            s_vals = silhouette_samples(sub_dist, sub_labels, metric="precomputed")
            train_wsil = float(np.average(s_vals, weights=sub_weights))
        except Exception:
            train_wsil = 0.0

    return ClusteredQuestion(
        question_id=dendro.question_id,
        variants=variants,
        cluster_members=cluster_members,
        spelling_to_variant=spelling_to_variant,
        variant_codes=variant_codes,
        rao_quadratic_entropy=dendro.rao_quadratic_entropy,
        lc_diversity_q1=dendro.lc_diversity_q1,
        lc_diversity_q2=dendro.lc_diversity_q2,
        cluster_shannon_entropy=cluster_entropy,
        n_answered_single=n_answered_single,
        n_multi_conflict=n_multi_conflict,
        n_unassigned_tail=n_unassigned_tail,
        selected_tau=distance_threshold,
        train_ami_region=train_ami,
        train_weighted_silhouette=train_wsil,
    )


def select_per_question_clustering(
    dendro: PrecomputedDendrogram,
    regions: np.ndarray,
    policy: str = "composite",
    fixed_tau: float = DEFAULT_CLUSTER_THRESHOLD,
    sil_weight: float = 0.30,
    ami_retention: float = 0.95,
    tau_candidates: tuple[float, ...] = DEFAULT_TAU_CANDIDATES,
    min_cluster_support: int = 3,
    tail_attach_threshold: float = 0.65,
    max_variants: int = 80,
    manual_merges: dict[str, str] | None = None,
    sim_config: SimilarityConfig | None = None,
) -> ClusteredQuestion:
    """Select an optimal per-question `tau_q` strictly on the training fold.

    Policies:
      - "fixed": uses `fixed_tau` for every question.
      - "ami_max": maximizes regional AMI(cluster_q, bundesland) on training rows.
      - "ami_sil_guarded": keeps taus retaining >= `ami_retention * max_AMI`, then maximizes wSil.
      - "composite": maximizes (1 - sil_weight) * norm(AMI) + sil_weight * norm(max(0, wSil)).
    """
    if policy == "fixed":
        return cut_dendrogram(
            dendro,
            distance_threshold=fixed_tau,
            min_cluster_support=min_cluster_support,
            tail_attach_threshold=tail_attach_threshold,
            max_variants=max_variants,
            manual_merges=manual_merges,
            sim_config=sim_config,
            regions=regions,
        )

    cands = [
        cut_dendrogram(
            dendro,
            distance_threshold=tau,
            min_cluster_support=min_cluster_support,
            tail_attach_threshold=tail_attach_threshold,
            max_variants=max_variants,
            manual_merges=manual_merges,
            sim_config=sim_config,
            regions=regions,
        )
        for tau in tau_candidates
    ]

    if policy == "ami_max":
        return max(cands, key=lambda c: (c.train_ami_region, c.train_weighted_silhouette, -c.selected_tau))

    if policy == "ami_sil_guarded":
        max_ami = max(c.train_ami_region for c in cands)
        thresh = max_ami * ami_retention if max_ami > 0.0 else -1.0
        eligible = [c for c in cands if c.train_ami_region >= thresh]
        return max(eligible, key=lambda c: (c.train_weighted_silhouette, c.train_ami_region, -c.selected_tau))

    if policy == "composite":
        amis = [c.train_ami_region for c in cands]
        sils = [max(0.0, c.train_weighted_silhouette) for c in cands]
        a_min, a_max = min(amis), max(amis)
        s_min, s_max = min(sils), max(sils)

        def _score(c: ClusteredQuestion) -> tuple[float, float, float]:
            na = (c.train_ami_region - a_min) / (a_max - a_min) if a_max > a_min + 1e-12 else 0.5
            ns = (max(0.0, c.train_weighted_silhouette) - s_min) / (s_max - s_min) if s_max > s_min + 1e-12 else 0.5
            return ((1.0 - sil_weight) * na + sil_weight * ns, c.train_ami_region, -c.selected_tau)

        return max(cands, key=_score)

    raise ValueError(f"Unknown tau selection policy: {policy}")


def cluster_question_answers(
    question_id: str,
    model_answers: list[str],
    train_indices: list[int] | None = None,
    distance_threshold: float = DEFAULT_CLUSTER_THRESHOLD,
    min_cluster_support: int = 3,
    tail_attach_threshold: float = 0.65,
    max_variants: int = 80,
    manual_merges: dict[str, str] | None = None,
    sim_config: SimilarityConfig | None = None,
    regions: np.ndarray | None = None,
) -> ClusteredQuestion:
    """Convenience single-question clustering wrapper (builds dendrogram and cuts at threshold)."""
    dendro = precompute_question_dendrogram(
        question_id=question_id,
        model_answers=model_answers,
        train_indices=train_indices,
        sim_config=sim_config,
    )
    return cut_dendrogram(
        dendro=dendro,
        distance_threshold=distance_threshold,
        min_cluster_support=min_cluster_support,
        tail_attach_threshold=tail_attach_threshold,
        max_variants=max_variants,
        manual_merges=manual_merges,
        sim_config=sim_config,
        regions=regions,
    )
