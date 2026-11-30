"""Parallelized leakage-free nested 5-fold CV with Optuna TPE HPO, per-question tau, and PMI alignment."""

from __future__ import annotations

import argparse
import json
import math
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import optuna
from joblib import Parallel, delayed

from .calibration import (
    MatcherChannelStats,
    compose_channel_matrix,
    fit_matcher_channel,
    stratified_fold_indices,
)
from scipy.cluster.hierarchy import linkage
from scipy.spatial.distance import squareform

from .clustering import (
    ClusteredQuestion,
    PrecomputedDendrogram,
    compute_pairwise_similarity_matrix,
    compute_similarity_diversity,
    precompute_question_dendrogram,
    select_per_question_clustering,
)
from .constants import MAX_STEPS, NA_CODE, PROB_TOL
from .engine import (
    StoppingParams,
    compute_regional_distribution,
    evaluate_stopping,
    expected_ig,
    precompute_row_entropies,
    rank_live_top_twins,
    tied_top_indices,
    update_posterior,
)
from .io_adapter import FormSurvey, load_form_survey, load_or_create_alias_key
from .pmi_align import PmiAlignmentModel
from .text_matcher import QuestionMatcher, SimilarityConfig, split_normalized_segments

optuna.logging.set_verbosity(optuna.logging.WARNING)

LOG_9 = math.log(9.0)


@dataclass(frozen=True)
class HyperParams:
    tau_policy: str = "composite"  # "composite" | "ami_sil_guarded" | "fixed"
    fixed_tau: float = 0.20
    sil_weight: float = 0.30
    ami_retention: float = 0.95
    pmi_weight: float = 0.0
    delta: float = 0.15
    temperature: float = 1.6
    min_cluster_support: int = 3

    def to_dict(self) -> dict[str, object]:
        return {
            "tauPolicy": self.tau_policy,
            "fixedTau": round(self.fixed_tau, 4),
            "silWeight": round(self.sil_weight, 4),
            "amiRetention": round(self.ami_retention, 4),
            "pmiWeight": round(self.pmi_weight, 4),
            "delta": round(self.delta, 4),
            "temperature": round(self.temperature, 4),
            "minClusterSupport": int(self.min_cluster_support),
        }


@dataclass
class FittedFoldModel:
    params: HyperParams
    candidate_indices: list[int]
    candidate_indices_arr: np.ndarray
    candidate_X: np.ndarray
    candidate_regions: list[str]
    candidate_answered: list[int]
    candidate_anon_codes: list[str]
    clustered_questions: list[ClusteredQuestion]
    matchers: list[QuestionMatcher]
    channel_stats: list[MatcherChannelStats]
    C_matrices: list[np.ndarray]
    row_entropies: list[np.ndarray]
    full_X: np.ndarray


def precompute_text_sim_lookups(survey: FormSurvey, n_jobs: int = -1) -> list[tuple[np.ndarray, np.ndarray]]:
    """Precompute granularity-invariant blended text similarity lookups for all questions."""
    n = len(survey.participants)
    n_q = len(survey.questions)

    def _one_q(q_idx: int) -> tuple[np.ndarray, np.ndarray]:
        segs_per_p: list[str | None] = []
        uniq: set[str] = set()
        for i in range(n):
            segs = split_normalized_segments(survey.model_answers[i][q_idx])
            if len(segs) == 1:
                segs_per_p.append(segs[0])
                uniq.add(segs[0])
            else:
                segs_per_p.append(None)
        u_list = sorted(uniq)
        idx_map = {s: idx for idx, s in enumerate(u_list)}
        # Use baseline 0.70 Lev + 0.30 KP as a fixed neutral yardstick independent of model tuning
        sim_mat = compute_pairwise_similarity_matrix(u_list, sim_config=SimilarityConfig())
        p_sp_idx = np.array([idx_map[s] if s is not None else -1 for s in segs_per_p], dtype=np.int32)
        return p_sp_idx, sim_mat

    return Parallel(n_jobs=n_jobs)(delayed(_one_q)(q_idx) for q_idx in range(n_q))


def collect_training_spelling_counts(survey: FormSurvey, train_idx: list[int]) -> list[Counter[str]]:
    """Collect single-segment normalized spelling frequencies strictly from `train_idx`."""
    n_q = len(survey.questions)
    counts: list[Counter[str]] = []
    for q_idx in range(n_q):
        c: Counter[str] = Counter()
        for i in train_idx:
            segs = split_normalized_segments(survey.model_answers[i][q_idx])
            if len(segs) == 1:
                c[segs[0]] += 1
        counts.append(c)
    return counts


def _precompute_fold_dendrograms(
    survey: FormSurvey,
    train_idx: list[int],
    sim_config: SimilarityConfig,
) -> list[PrecomputedDendrogram]:
    n_total = len(survey.participants)
    n_q = len(survey.questions)
    return [
        precompute_question_dendrogram(
            question_id=survey.questions[q_idx].question_id,
            model_answers=[survey.model_answers[i][q_idx] for i in range(n_total)],
            train_indices=train_idx,
            sim_config=sim_config,
        )
        for q_idx in range(n_q)
    ]


def _fit_from_dendrograms(
    survey: FormSurvey,
    train_idx: list[int],
    regions: np.ndarray,
    dendrograms: list[PrecomputedDendrogram],
    params: HyperParams,
    sim_config: SimilarityConfig,
    seed: int = 42,
) -> tuple[
    list[ClusteredQuestion],
    list[QuestionMatcher],
    list[MatcherChannelStats],
    np.ndarray,
]:
    n_total = len(survey.participants)
    n_q = len(survey.questions)
    full_X = np.full((n_total, n_q), NA_CODE, dtype=np.uint8)
    clustered: list[ClusteredQuestion] = []
    matchers: list[QuestionMatcher] = []
    stats_list: list[MatcherChannelStats] = []

    for q_idx in range(n_q):
        cq = select_per_question_clustering(
            dendro=dendrograms[q_idx],
            regions=regions,
            policy=params.tau_policy,
            fixed_tau=params.fixed_tau,
            sil_weight=params.sil_weight,
            ami_retention=params.ami_retention,
            min_cluster_support=params.min_cluster_support,
            sim_config=sim_config,
        )
        clustered.append(cq)
        full_X[:, q_idx] = cq.variant_codes

        tr_texts = [survey.model_answers[i][q_idx] for i in train_idx]
        tr_labels = [int(cq.variant_codes[i]) for i in train_idx]
        V = max(1, len(cq.variants))

        matcher = QuestionMatcher.fit(tr_texts, tr_labels, V, sim_config=sim_config)
        stats = fit_matcher_channel(
            tr_texts,
            tr_labels,
            V,
            n_folds=5,
            seed=seed + q_idx,
            sim_config=sim_config,
        )
        matchers.append(matcher)
        stats_list.append(stats)

    return clustered, matchers, stats_list, full_X


def _build_fold_model(
    survey: FormSurvey,
    train_idx: list[int],
    params: HyperParams,
    min_answered_ratio: float,
    clustered: list[ClusteredQuestion],
    matchers: list[QuestionMatcher],
    stats_list: list[MatcherChannelStats],
    full_X: np.ndarray,
) -> FittedFoldModel:
    n_q = len(survey.questions)
    min_ans = int(math.ceil(min_answered_ratio * n_q))

    cand_idx = [i for i in train_idx if int(np.sum(full_X[i] != NA_CODE)) >= min_ans]
    if len(cand_idx) < 2:
        cand_idx = list(train_idx)

    C_matrices: list[np.ndarray] = []
    row_ents: list[np.ndarray] = []
    for st in stats_list:
        _, C_q = compose_channel_matrix(st.M_q, st.f_q, st.u_q, st.m_q, params.delta)
        C_matrices.append(C_q)
        row_ents.append(precompute_row_entropies(C_q))

    cand_X = full_X[cand_idx]
    cand_regions = [survey.participants[i].bundesland for i in cand_idx]
    cand_answered = [int(np.sum(cand_X[r] != NA_CODE)) for r in range(len(cand_idx))]
    cand_anon = [survey.participants[i].anon_code for i in cand_idx]

    return FittedFoldModel(
        params=params,
        candidate_indices=cand_idx,
        candidate_indices_arr=np.array(cand_idx, dtype=np.int32),
        candidate_X=cand_X,
        candidate_regions=cand_regions,
        candidate_answered=cand_answered,
        candidate_anon_codes=cand_anon,
        clustered_questions=clustered,
        matchers=matchers,
        channel_stats=stats_list,
        C_matrices=C_matrices,
        row_entropies=row_ents,
        full_X=full_X,
    )


def _score_reserved(
    p: np.ndarray,
    model: FittedFoldModel,
    user_idx: int,
    reserved_qs: list[int],
    text_lookups: list[tuple[np.ndarray, np.ndarray]],
    user_bundesland: str,
    answers_sig: str,
    insufficient_data: bool = False,
) -> dict[str, float]:
    """Compute granularity-invariant (text sim, region hit, region NLL) + cluster agreement metrics."""
    pw_text_sims: list[float] = []
    top1_text_sims: list[float] = []
    pw_scores: list[float] = []
    pw_covs: list[float] = []
    t1_scores: list[float] = []
    t1_covs: list[float] = []
    disp_scores: list[float] = []
    disp_covs: list[float] = []

    tied_top = [] if insufficient_data else tied_top_indices(p, tol=PROB_TOL)
    live_top = (
        []
        if insufficient_data
        else rank_live_top_twins(
            p,
            model.candidate_answered,
            model.candidate_anon_codes,
            answers_sig,
            top_k=1,
        )
    )
    top_orig = model.candidate_indices[live_top[0]] if live_top else -1
    user_gold_row = model.full_X[user_idx]

    for q in reserved_qs:
        p_sp_idx, sim_mat = text_lookups[q]
        u_sp = int(p_sp_idx[user_idx])
        if u_sp >= 0:
            cand_sps = p_sp_idx[model.candidate_indices_arr]
            known_txt = cand_sps >= 0
            cov_txt = float(p[known_txt].sum())
            if cov_txt > PROB_TOL:
                pw_text_sims.append(float(np.dot(p[known_txt], sim_mat[u_sp, cand_sps[known_txt]]) / cov_txt))
            if top_orig >= 0 and int(p_sp_idx[top_orig]) >= 0:
                top1_text_sims.append(float(sim_mat[u_sp, int(p_sp_idx[top_orig])]))

        gold = int(user_gold_row[q])
        if gold == NA_CODE:
            continue
        col = model.candidate_X[:, q]
        known_mask = col != NA_CODE
        cov = float(p[known_mask].sum())
        pw_covs.append(cov)
        if cov > PROB_TOL:
            agree_mass = float(p[known_mask & (col == gold)].sum())
            pw_scores.append(agree_mass / cov)

        if tied_top:
            known_tied = [idx for idx in tied_top if col[idx] != NA_CODE]
            t1_covs.append(len(known_tied) / len(tied_top))
            if known_tied:
                t1_scores.append(sum(1 for idx in known_tied if col[idx] == gold) / len(known_tied))
        else:
            t1_covs.append(0.0)

        if live_top:
            w_idx = live_top[0]
            if col[w_idx] != NA_CODE:
                disp_covs.append(1.0)
                disp_scores.append(1.0 if col[w_idx] == gold else 0.0)
            else:
                disp_covs.append(0.0)
        else:
            disp_covs.append(0.0)

    reg_dist = compute_regional_distribution(p, model.candidate_regions)
    if user_bundesland != "Unbekannt" and reg_dist:
        top_reg = max(reg_dist.items(), key=lambda kv: kv[1])[0]
        reg_hit = 1.0 if (not insufficient_data and top_reg == user_bundesland) else 0.0
        reg_nll = -math.log(max(reg_dist.get(user_bundesland, 0.0), 1e-6))
    else:
        reg_hit = float("nan")
        reg_nll = float("nan")

    return {
        "pw_text_sim": float(np.mean(pw_text_sims)) if pw_text_sims else float("nan"),
        "top1_text_sim": float(np.mean(top1_text_sims)) if top1_text_sims else float("nan"),
        "region_hit": reg_hit,
        "region_nll": reg_nll,
        "pw_agreement": float(np.mean(pw_scores)) if pw_scores else float("nan"),
        "pw_coverage": float(np.mean(pw_covs)) if pw_covs else 0.0,
        "tie_top1_agreement": float(np.mean(t1_scores)) if t1_scores else float("nan"),
        "tie_top1_coverage": float(np.mean(t1_covs)) if t1_covs else 0.0,
        "disp_top1_agreement": float(np.mean(disp_scores)) if disp_scores else float("nan"),
        "disp_top1_coverage": float(np.mean(disp_covs)) if disp_covs else 0.0,
        "abstained": 1.0 if insufficient_data else 0.0,
    }


def _replay_user_adaptive(
    survey: FormSurvey,
    model: FittedFoldModel,
    user_idx: int,
    askable_qs: list[int],
    max_steps: int = MAX_STEPS,
    enable_stopping: bool = False,
    stopping_params: StoppingParams | None = None,
) -> tuple[np.ndarray, int, int, str | None, bool, str, dict[str, int]]:
    n_cand = len(model.candidate_indices)
    p = np.full(n_cand, 1.0 / n_cand, dtype=np.float64)
    remaining = list(askable_qs)
    steps = 0
    recognized = 0
    sig_parts: list[str] = []
    match_stats = {"exact": 0, "fuzzy": 0, "ambig": 0, "unrec": 0}
    stop_reason: str | None = None
    insufficient = False
    temp = model.params.temperature

    while remaining and steps < max_steps:
        best_q = remaining[0]
        best_ig = -1.0
        for q in remaining:
            ig = expected_ig(p, model.candidate_X[:, q], model.C_matrices[q], model.row_entropies[q])
            if ig > best_ig:
                best_ig = ig
                best_q = q

        if enable_stopping and steps > 0:
            reg_dist = compute_regional_distribution(p, model.candidate_regions)
            dec = evaluate_stopping(
                p=p,
                steps=steps,
                recognized_count=recognized,
                has_unasked=True,
                max_ig=best_ig,
                regional_dist=reg_dist,
                max_steps=max_steps,
                params=stopping_params,
            )
            if dec.should_stop:
                stop_reason = dec.stop_reason
                insufficient = dec.insufficient_data
                break

        remaining.remove(best_q)
        raw_text = survey.model_answers[user_idx][best_q]
        matcher = model.matchers[best_q]
        obs_y, used_exact = matcher.match(raw_text)
        steps += 1
        sig_parts.append(f"{best_q}:{obs_y}")

        if obs_y == matcher.ambig_index:
            match_stats["ambig"] += 1
        elif obs_y == matcher.unrec_index:
            match_stats["unrec"] += 1
        else:
            if used_exact:
                match_stats["exact"] += 1
            else:
                match_stats["fuzzy"] += 1

        p, was_rec = update_posterior(
            p, model.candidate_X[:, best_q], model.C_matrices[best_q], obs_y, temperature=temp
        )
        if was_rec:
            recognized += 1

    if enable_stopping and stop_reason is None:
        reg_dist = compute_regional_distribution(p, model.candidate_regions)
        max_ig_rem = (
            max(
                expected_ig(p, model.candidate_X[:, q], model.C_matrices[q], model.row_entropies[q])
                for q in remaining
            )
            if remaining
            else 0.0
        )
        dec = evaluate_stopping(
            p=p,
            steps=steps,
            recognized_count=recognized,
            has_unasked=bool(remaining),
            max_ig=max_ig_rem,
            regional_dist=reg_dist,
            max_steps=max_steps,
            params=stopping_params,
        )
        stop_reason = dec.stop_reason or "max_steps"
        insufficient = dec.insufficient_data

    return p, steps, recognized, stop_reason, insufficient, "|".join(sig_parts), match_stats


def _replay_user_random(
    survey: FormSurvey,
    model: FittedFoldModel,
    user_idx: int,
    askable_qs: list[int],
    rng: np.random.Generator,
    max_steps: int = MAX_STEPS,
) -> tuple[np.ndarray, str]:
    n_cand = len(model.candidate_indices)
    p = np.full(n_cand, 1.0 / n_cand, dtype=np.float64)
    chosen = rng.choice(askable_qs, size=min(max_steps, len(askable_qs)), replace=False).tolist()
    sig_parts: list[str] = []
    temp = model.params.temperature
    for q in chosen:
        raw_text = survey.model_answers[user_idx][q]
        obs_y, _ = model.matchers[q].match(raw_text)
        sig_parts.append(f"{q}:{obs_y}")
        p, _ = update_posterior(
            p, model.candidate_X[:, q], model.C_matrices[q], obs_y, temperature=temp
        )
    return p, "|".join(sig_parts)


def _composite_objective(top1_text_sim: float, region_hit: float, region_nll: float) -> float:
    """Granularity-invariant inner-CV objective balancing word fidelity, regional accuracy, and calibration."""
    cal_score = max(0.0, 1.0 - (region_nll / LOG_9))
    return 0.45 * top1_text_sim + 0.35 * region_hit + 0.20 * cal_score


def _evaluate_outer_fold(
    fold: int,
    survey: FormSurvey,
    outer_folds: list[int],
    regions: np.ndarray,
    region_labels: list[int],
    text_lookups: list[tuple[np.ndarray, np.ndarray]],
    r_eval: int,
    min_user_answered: int,
    min_answered_ratio: float,
    n_random_draws: int,
    optuna_trials: int,
    use_pmi: bool,
    seed: int,
) -> dict[str, object]:
    """Run inner Optuna tuning and outer held-out replay for one outer fold (parallel worker)."""
    n_q = len(survey.questions)
    train_idx = [i for i, f in enumerate(outer_folds) if f != fold]
    test_idx = [i for i, f in enumerate(outer_folds) if f == fold]

    # Inner 80/20 stratified validation split strictly inside train_idx
    tr_reg_labels = [region_labels[i] for i in train_idx]
    inner_folds = stratified_fold_indices(tr_reg_labels, n_folds=5, seed=seed + 100 + fold)
    inner_tr = [train_idx[k] for k, f in enumerate(inner_folds) if f != 0]
    inner_val = [train_idx[k] for k, f in enumerate(inner_folds) if f == 0]

    # Pre-filter inner_val users with enough single-segment answered items (independent of tau!)
    inner_val_eval: list[tuple[int, list[int], list[int]]] = []
    for u_idx in inner_val[:140]:
        t_ans = [q for q in range(n_q) if int(text_lookups[q][0][u_idx]) >= 0]
        if len(t_ans) < min_user_answered:
            continue
        rng_u = np.random.default_rng(seed + u_idx * 31)
        perm = rng_u.permutation(t_ans).tolist()
        inner_val_eval.append((u_idx, perm[:r_eval], perm[r_eval:]))

    # Fit inner PMI alignment model strictly on inner_tr (zero leakage!)
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    pmi_inner: PmiAlignmentModel | None = None
    if use_pmi:
        pmi_inner = PmiAlignmentModel.fit_from_corpus(collect_training_spelling_counts(survey, inner_tr))

    pmi_weight_choices = [0.0, 0.35, 0.65, 1.0] if use_pmi else [0.0]

    # Precompute base (Lev+KP) and pure PMI similarity matrices ONCE, then blend via vectorized NumPy
    base_sc = SimilarityConfig.from_pmi_weight(0.0, pmi_model=None)
    base_dendros = _precompute_fold_dendrograms(survey, inner_tr, base_sc)
    dendro_cache: dict[float, tuple[SimilarityConfig, list[PrecomputedDendrogram]]] = {
        0.0: (base_sc, base_dendros)
    }

    if use_pmi and pmi_inner is not None:
        pmi_only_sc = SimilarityConfig.from_pmi_weight(1.0, pmi_model=pmi_inner)
        pmi_sim_mats = [
            compute_pairwise_similarity_matrix(d.unique_spellings, sim_config=pmi_only_sc)
            for d in base_dendros
        ]
        for w_pmi in pmi_weight_choices:
            if w_pmi == 0.0:
                continue
            sc = SimilarityConfig.from_pmi_weight(pmi_weight=w_pmi, pmi_model=pmi_inner)
            blended_dendros: list[PrecomputedDendrogram] = []
            for base_d, pmi_sim in zip(base_dendros, pmi_sim_mats):
                if not base_d.unique_spellings:
                    blended_dendros.append(base_d)
                    continue
                sim_mat = (1.0 - w_pmi) * base_d.sim_matrix + w_pmi * pmi_sim
                counts_arr = np.array([base_d.freq[s] for s in base_d.unique_spellings], dtype=np.float64)
                rao, lc1, lc2 = compute_similarity_diversity(sim_mat, counts_arr)
                dist_mat = np.clip(1.0 - sim_mat, 0.0, 1.0)
                np.fill_diagonal(dist_mat, 0.0)
                dist_mat = 0.5 * (dist_mat + dist_mat.T)
                z_mat = (
                    linkage(squareform(dist_mat, checks=False), method="average")
                    if len(base_d.unique_spellings) > 1
                    else None
                )
                blended_dendros.append(
                    PrecomputedDendrogram(
                        question_id=base_d.question_id,
                        unique_spellings=base_d.unique_spellings,
                        freq=base_d.freq,
                        display_case_counts=base_d.display_case_counts,
                        sim_matrix=sim_mat,
                        dist_matrix=dist_mat,
                        linkage_matrix=z_mat,
                        rao_quadratic_entropy=rao,
                        lc_diversity_q1=lc1,
                        lc_diversity_q2=lc2,
                        row_segments=base_d.row_segments,
                        fit_indices=base_d.fit_indices,
                        is_partial_fit=base_d.is_partial_fit,
                    )
                )
            dendro_cache[w_pmi] = (sc, blended_dendros)

    # Cache expensive OOF M_q fits by clustering key so (delta, temperature) sweeps run in <0.2s
    base_cache: dict[
        tuple,
        tuple[list[ClusteredQuestion], list[QuestionMatcher], list[MatcherChannelStats], np.ndarray],
    ] = {}

    def _objective(trial: optuna.Trial) -> float:
        w_pmi = float(trial.suggest_categorical("pmi_weight", pmi_weight_choices))
        tau_policy = str(trial.suggest_categorical("tau_policy", ["composite", "ami_sil_guarded", "fixed"]))
        fixed_tau = (
            float(trial.suggest_categorical("fixed_tau", [0.15, 0.20, 0.25, 0.30]))
            if tau_policy == "fixed"
            else 0.20
        )
        sil_weight = (
            float(trial.suggest_categorical("sil_weight", [0.15, 0.25, 0.35, 0.45]))
            if tau_policy == "composite"
            else 0.30
        )
        ami_retention = (
            float(trial.suggest_categorical("ami_retention", [0.90, 0.95, 0.98]))
            if tau_policy == "ami_sil_guarded"
            else 0.95
        )
        min_sup = int(trial.suggest_categorical("min_cluster_support", [2, 3, 4]))
        delta = float(trial.suggest_float("delta", 0.08, 0.35, step=0.03))
        temperature = float(trial.suggest_float("temperature", 1.0, 2.2, step=0.2))

        hp = HyperParams(
            tau_policy=tau_policy,
            fixed_tau=fixed_tau,
            sil_weight=sil_weight,
            ami_retention=ami_retention,
            pmi_weight=w_pmi,
            delta=delta,
            temperature=temperature,
            min_cluster_support=min_sup,
        )
        cache_key = (w_pmi, tau_policy, fixed_tau, sil_weight, ami_retention, min_sup)
        sc, dendros = dendro_cache[w_pmi]
        if cache_key not in base_cache:
            base_cache[cache_key] = _fit_from_dendrograms(
                survey, inner_tr, regions, dendros, hp, sc, seed=seed + fold * 10
            )
        cl, ma, st, fx = base_cache[cache_key]
        inner_model = _build_fold_model(survey, inner_tr, hp, min_answered_ratio, cl, ma, st, fx)

        t1_sims: list[float] = []
        reg_hits: list[float] = []
        reg_nlls: list[float] = []

        for u_idx, reserved, askable in inner_val_eval:
            p_u, _, _, _, _, sig_u, _ = _replay_user_adaptive(
                survey, inner_model, u_idx, askable, max_steps=MAX_STEPS, enable_stopping=False
            )
            res = _score_reserved(
                p_u,
                inner_model,
                u_idx,
                reserved,
                text_lookups,
                survey.participants[u_idx].bundesland,
                sig_u,
            )
            if not math.isnan(res["top1_text_sim"]):
                t1_sims.append(res["top1_text_sim"])
            if not math.isnan(res["region_hit"]):
                reg_hits.append(res["region_hit"])
                reg_nlls.append(res["region_nll"])

        if not t1_sims or not reg_hits:
            return 0.0
        return _composite_objective(
            float(np.mean(t1_sims)), float(np.mean(reg_hits)), float(np.mean(reg_nlls))
        )

    study = optuna.create_study(
        direction="maximize",
        sampler=optuna.samplers.TPESampler(seed=seed + fold * 7919),
    )
    # Enqueue 3 strong initial baselines (per-question composite + tempered, guarded + PMI, untempered)
    study.enqueue_trial(
        {
            "pmi_weight": 0.0,
            "tau_policy": "composite",
            "sil_weight": 0.25,
            "min_cluster_support": 3,
            "delta": 0.17,
            "temperature": 1.6,
        }
    )
    if use_pmi:
        study.enqueue_trial(
            {
                "pmi_weight": 0.65,
                "tau_policy": "ami_sil_guarded",
                "ami_retention": 0.95,
                "min_cluster_support": 3,
                "delta": 0.17,
                "temperature": 1.8,
            }
        )
        study.enqueue_trial(
            {
                "pmi_weight": 1.0,
                "tau_policy": "composite",
                "sil_weight": 0.25,
                "min_cluster_support": 3,
                "delta": 0.20,
                "temperature": 1.8,
            }
        )

    study.optimize(_objective, n_trials=optuna_trials)
    bp = study.best_params
    best_hp = HyperParams(
        tau_policy=str(bp["tau_policy"]),
        fixed_tau=float(bp.get("fixed_tau", 0.20)),
        sil_weight=float(bp.get("sil_weight", 0.30)),
        ami_retention=float(bp.get("ami_retention", 0.95)),
        pmi_weight=float(bp["pmi_weight"]),
        delta=float(bp["delta"]),
        temperature=float(bp["temperature"]),
        min_cluster_support=int(bp["min_cluster_support"]),
    )

    # Fit outer model strictly on all train_idx (re-inducing PMI on train_idx if pmi_weight > 0)
    pmi_outer = (
        PmiAlignmentModel.fit_from_corpus(collect_training_spelling_counts(survey, train_idx))
        if best_hp.pmi_weight > 0.0
        else None
    )
    sc_out = SimilarityConfig.from_pmi_weight(pmi_weight=best_hp.pmi_weight, pmi_model=pmi_outer)
    dendros_out = _precompute_fold_dendrograms(survey, train_idx, sc_out)
    cl_out, ma_out, st_out, fx_out = _fit_from_dendrograms(
        survey, train_idx, regions, dendros_out, best_hp, sc_out, seed=seed + 1000 + fold
    )
    outer_model = _build_fold_model(
        survey, train_idx, best_hp, min_answered_ratio, cl_out, ma_out, st_out, fx_out
    )

    stopping_params = StoppingParams()
    exp_a_adaptive: list[dict[str, float]] = []
    exp_a_random: list[dict[str, float]] = []
    exp_b_live: list[dict[str, float]] = []
    exp_b_steps: list[int] = []
    stop_reason_counts: dict[str, int] = {}
    match_totals = {"exact": 0, "fuzzy": 0, "ambig": 0, "unrec": 0}
    evaluated_users = 0
    excluded_users = 0

    for u_idx in test_idx:
        t_ans = [q for q in range(n_q) if int(text_lookups[q][0][u_idx]) >= 0]
        if len(t_ans) < min_user_answered:
            excluded_users += 1
            continue
        evaluated_users += 1

        rng_u = np.random.default_rng(seed + u_idx * 97 + 13)
        perm = rng_u.permutation(t_ans).tolist()
        reserved = perm[:r_eval]
        askable = perm[r_eval:]
        u_reg = survey.participants[u_idx].bundesland

        # Exp A: Fixed-10 Adaptive EIG
        p_ad, _, _, _, _, sig_ad, m_stats = _replay_user_adaptive(
            survey, outer_model, u_idx, askable, max_steps=MAX_STEPS, enable_stopping=False
        )
        for k, v in m_stats.items():
            match_totals[k] += v
        exp_a_adaptive.append(
            _score_reserved(p_ad, outer_model, u_idx, reserved, text_lookups, u_reg, sig_ad)
        )

        # Exp A: Random-10 averaged over n_random_draws
        rand_draws = []
        for d in range(n_random_draws):
            rng_r = np.random.default_rng(seed + u_idx * 1009 + d * 17)
            p_rd, sig_rd = _replay_user_random(survey, outer_model, u_idx, askable, rng_r, max_steps=MAX_STEPS)
            rand_draws.append(
                _score_reserved(p_rd, outer_model, u_idx, reserved, text_lookups, u_reg, sig_rd)
            )
        exp_a_random.append(
            {k: float(np.nanmean([rd[k] for rd in rand_draws])) for k in rand_draws[0].keys()}
        )

        # Exp B: Live-Policy Adaptive EIG with region-guarded stopping
        p_lv, steps_lv, _, reason_lv, insuff_lv, sig_lv, _ = _replay_user_adaptive(
            survey,
            outer_model,
            u_idx,
            askable,
            max_steps=MAX_STEPS,
            enable_stopping=True,
            stopping_params=stopping_params,
        )
        exp_b_steps.append(steps_lv)
        r_key = reason_lv or "unknown"
        stop_reason_counts[r_key] = stop_reason_counts.get(r_key, 0) + 1
        exp_b_live.append(
            _score_reserved(
                p_lv,
                outer_model,
                u_idx,
                reserved,
                text_lookups,
                u_reg,
                sig_lv,
                insufficient_data=insuff_lv,
            )
        )

    mean_tau_q = float(np.mean([cq.selected_tau for cq in cl_out]))
    mean_v = float(np.mean([len(cq.variants) for cq in cl_out]))

    return {
        "fold": fold,
        "bestParams": best_hp.to_dict(),
        "innerBestObjective": round(float(study.best_value), 4),
        "meanSelectedTau": round(mean_tau_q, 4),
        "meanVariantsPerQ": round(mean_v, 2),
        "evaluatedUsers": evaluated_users,
        "excludedUsers": excluded_users,
        "matchTotals": match_totals,
        "expAAdaptive": exp_a_adaptive,
        "expARandom": exp_a_random,
        "expBLive": exp_b_live,
        "expBSteps": exp_b_steps,
        "stopReasons": stop_reason_counts,
    }


def run_nested_cv(
    survey: FormSurvey,
    min_answered_ratio: float = 0.60,
    n_outer_folds: int = 5,
    n_random_draws: int = 5,
    optuna_trials: int = 20,
    use_pmi: bool = True,
    n_jobs: int = -1,
    seed: int = 42,
) -> dict[str, object]:
    """Run parallelized leakage-free nested 5-fold CV with Optuna TPE HPO."""
    t0 = time.time()
    n_total = len(survey.participants)
    n_q = len(survey.questions)
    r_eval = 15 if n_q >= 30 else 10
    min_user_answered = MAX_STEPS + r_eval

    regions = np.array([p.bundesland for p in survey.participants])
    region_to_int = {r: i for i, r in enumerate(sorted(set(regions)))}
    region_labels = [region_to_int[r] for r in regions]
    outer_folds = stratified_fold_indices(region_labels, n_folds=n_outer_folds, seed=seed)

    text_lookups = precompute_text_sim_lookups(survey, n_jobs=n_jobs)

    fold_results: list[dict[str, object]] = Parallel(n_jobs=min(n_outer_folds, n_jobs) if n_jobs > 0 else n_outer_folds)(
        delayed(_evaluate_outer_fold)(
            fold=fold,
            survey=survey,
            outer_folds=outer_folds,
            regions=regions,
            region_labels=region_labels,
            text_lookups=text_lookups,
            r_eval=r_eval,
            min_user_answered=min_user_answered,
            min_answered_ratio=min_answered_ratio,
            n_random_draws=n_random_draws,
            optuna_trials=optuna_trials,
            use_pmi=use_pmi,
            seed=seed,
        )
        for fold in range(n_outer_folds)
    )

    exp_a_adaptive: list[dict[str, float]] = []
    exp_a_random: list[dict[str, float]] = []
    exp_b_live: list[dict[str, float]] = []
    exp_b_steps: list[int] = []
    stop_reason_counts: dict[str, int] = {}
    match_totals = {"exact": 0, "fuzzy": 0, "ambig": 0, "unrec": 0}
    fold_summaries: list[dict[str, object]] = []
    evaluated_users = 0
    excluded_users = 0

    for fr in fold_results:
        evaluated_users += int(fr["evaluatedUsers"])  # type: ignore[arg-type]
        excluded_users += int(fr["excludedUsers"])  # type: ignore[arg-type]
        exp_a_adaptive.extend(fr["expAAdaptive"])  # type: ignore[arg-type]
        exp_a_random.extend(fr["expARandom"])  # type: ignore[arg-type]
        exp_b_live.extend(fr["expBLive"])  # type: ignore[arg-type]
        exp_b_steps.extend(fr["expBSteps"])  # type: ignore[arg-type]
        for k, v in fr["matchTotals"].items():  # type: ignore[union-attr]
            match_totals[k] += int(v)
        for k, v in fr["stopReasons"].items():  # type: ignore[union-attr]
            stop_reason_counts[k] = stop_reason_counts.get(k, 0) + int(v)
        fold_summaries.append(
            {
                "fold": fr["fold"],
                "innerBestObjective": fr["innerBestObjective"],
                "meanSelectedTau": fr["meanSelectedTau"],
                "meanVariantsPerQ": fr["meanVariantsPerQ"],
                **fr["bestParams"],  # type: ignore[arg-type]
            }
        )

    def _agg(records: list[dict[str, float]]) -> dict[str, float]:
        if not records:
            return {}
        return {k: round(float(np.nanmean([r[k] for r in records])), 4) for k in records[0].keys()}

    # Consensus hyperparameters across the 5 outer folds (mode for policy, median for numerics)
    policy_counts = Counter(str(fs["tauPolicy"]) for fs in fold_summaries)
    chosen_policy = policy_counts.most_common(1)[0][0]
    matching_policy_folds = [fs for fs in fold_summaries if fs["tauPolicy"] == chosen_policy]

    selected_params = {
        "tauPolicy": chosen_policy,
        "fixedTau": round(float(np.median([float(fs["fixedTau"]) for fs in matching_policy_folds])), 4),
        "silWeight": round(float(np.median([float(fs["silWeight"]) for fs in matching_policy_folds])), 4),
        "amiRetention": round(float(np.median([float(fs["amiRetention"]) for fs in matching_policy_folds])), 4),
        "pmiWeight": round(float(np.median([float(fs["pmiWeight"]) for fs in fold_summaries])), 4),
        "delta": round(float(np.median([float(fs["delta"]) for fs in fold_summaries])), 4),
        "temperature": round(float(np.median([float(fs["temperature"]) for fs in fold_summaries])), 4),
        "minClusterSupport": int(round(float(np.median([int(fs["minClusterSupport"]) for fs in fold_summaries])))),
    }

    ad_agg = _agg(exp_a_adaptive)
    rd_agg = _agg(exp_a_random)
    lv_agg = _agg(exp_b_live)

    return {
        "form": survey.form,
        "elapsedSeconds": round(time.time() - t0, 2),
        "optunaTrialsPerFold": optuna_trials,
        "usePmi": use_pmi,
        "nParticipants": n_total,
        "nQuestions": n_q,
        "rEval": r_eval,
        "minUserAnswered": min_user_answered,
        "evaluatedUsers": evaluated_users,
        "excludedUsers": excluded_users,
        "minCandidateAnsweredRatio": min_answered_ratio,
        "foldChosenParams": fold_summaries,
        "selectedParams": selected_params,
        "matcherReplayStats": match_totals,
        "experimentA_AdaptiveFixed10": ad_agg,
        "experimentA_RandomFixed10": rd_agg,
        "experimentA_GainAdaptiveMinusRandom": {
            k: round(ad_agg.get(k, 0.0) - rd_agg.get(k, 0.0), 4)
            for k in ("pw_text_sim", "top1_text_sim", "region_hit", "region_nll", "pw_agreement", "disp_top1_agreement")
        },
        "experimentB_LiveStopping": {
            **lv_agg,
            "meanSteps": round(float(np.mean(exp_b_steps)), 3) if exp_b_steps else 0.0,
            "meanStepsSaved": round(MAX_STEPS - float(np.mean(exp_b_steps)), 3) if exp_b_steps else 0.0,
            "stopReasons": dict(sorted(stop_reason_counts.items())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run parallel Optuna nested 5-fold CV for FB1 and FB2.")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--stimuli-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--forms", nargs="+", default=["FB1", "FB2"])
    parser.add_argument("--optuna-trials", type=int, default=20)
    parser.add_argument("--n-jobs", type=int, default=-1)
    parser.add_argument("--no-pmi", action="store_true")
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    secret_key = load_or_create_alias_key(args.out / "alias.key")

    report: dict[str, object] = {}
    for form in args.forms:
        survey = load_form_survey(form, args.data_dir, args.stimuli_dir, secret_key)
        res = run_nested_cv(
            survey,
            optuna_trials=args.optuna_trials,
            use_pmi=not args.no_pmi,
            n_jobs=args.n_jobs,
        )
        report[form] = res
        print(f"\n=== Parallel Optuna CV Summary: {form} ({res['elapsedSeconds']}s) ===")
        print(f"  Evaluated users: {res['evaluatedUsers']} (excluded: {res['excludedUsers']})")
        print(f"  Selected params: {res['selectedParams']}")
        print(f"  Exp A Adaptive-10: {res['experimentA_AdaptiveFixed10']}")
        print(f"  Exp A Random-10:   {res['experimentA_RandomFixed10']}")
        print(f"  Delta (Ad - Rand): {res['experimentA_GainAdaptiveMinusRandom']}")
        print(f"  Exp B Live-Stop:   {res['experimentB_LiveStopping']}")

    out_path = args.out / "cv_report.json"
    out_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )
    print(f"\nWrote CV report to {out_path}")


if __name__ == "__main__":
    main()
