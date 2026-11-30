"""Leakage-free nested paired 5-fold participant CV (Adaptive EIG vs. Random-10)."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .calibration import (
    MatcherChannelStats,
    compose_channel_matrix,
    fit_matcher_channel,
    stratified_fold_indices,
)
from .clustering import ClusteredQuestion, cluster_question_answers
from .constants import MAX_STEPS, NA_CODE, PROB_TOL
from .engine import (
    compute_regional_distribution,
    evaluate_stopping,
    expected_ig,
    precompute_row_entropies,
    rank_live_top_twins,
    tied_top_indices,
    update_posterior,
)
from .io_adapter import FormSurvey, load_form_survey, load_or_create_alias_key
from .text_matcher import QuestionMatcher


@dataclass
class FittedFoldModel:
    tau: float
    delta: float
    candidate_indices: list[int]  # Indices into survey.participants
    candidate_X: np.ndarray  # (N_cand, Q) uint8
    candidate_regions: list[str]
    candidate_answered: list[int]
    candidate_anon_codes: list[str]
    clustered_questions: list[ClusteredQuestion]
    matchers: list[QuestionMatcher]
    channel_stats: list[MatcherChannelStats]
    C_matrices: list[np.ndarray]
    row_entropies: list[np.ndarray]
    # Full-survey variant codes projected strictly from training clusters (for scoring test users)
    full_X: np.ndarray  # (N_total, Q) uint8


def _fit_fold_base(
    survey: FormSurvey,
    train_idx: list[int],
    tau: float,
    seed: int = 42,
) -> tuple[
    list[ClusteredQuestion],
    list[QuestionMatcher],
    list[MatcherChannelStats],
    np.ndarray,
]:
    """Fit clustering, QuestionMatcher, and OOF M_q strictly on `train_idx` (decoupled from delta)."""
    n_total = len(survey.participants)
    n_q = len(survey.questions)
    full_X = np.full((n_total, n_q), NA_CODE, dtype=np.uint8)
    clustered: list[ClusteredQuestion] = []
    matchers: list[QuestionMatcher] = []
    stats_list: list[MatcherChannelStats] = []

    for q_idx, q_meta in enumerate(survey.questions):
        col_texts = [survey.model_answers[i][q_idx] for i in range(n_total)]
        cq = cluster_question_answers(
            question_id=q_meta.question_id,
            model_answers=col_texts,
            train_indices=train_idx,
            distance_threshold=tau,
        )
        clustered.append(cq)
        full_X[:, q_idx] = cq.variant_codes

        tr_texts = [col_texts[i] for i in train_idx]
        tr_labels = [int(cq.variant_codes[i]) for i in train_idx]
        V = max(1, len(cq.variants))

        matcher = QuestionMatcher.fit(tr_texts, tr_labels, V)
        stats = fit_matcher_channel(tr_texts, tr_labels, V, n_folds=5, seed=seed + q_idx)
        matchers.append(matcher)
        stats_list.append(stats)

    return clustered, matchers, stats_list, full_X


def _build_fold_model(
    survey: FormSurvey,
    train_idx: list[int],
    tau: float,
    delta: float,
    min_answered_ratio: float,
    clustered: list[ClusteredQuestion],
    matchers: list[QuestionMatcher],
    stats_list: list[MatcherChannelStats],
    full_X: np.ndarray,
) -> FittedFoldModel:
    n_q = len(survey.questions)
    min_ans = int(np.ceil(min_answered_ratio * n_q))

    cand_idx = [
        i
        for i in train_idx
        if int(np.sum(full_X[i] != NA_CODE)) >= min_ans
    ]
    if len(cand_idx) < 2:
        cand_idx = list(train_idx)

    C_matrices: list[np.ndarray] = []
    row_ents: list[np.ndarray] = []
    for st in stats_list:
        _, C_q = compose_channel_matrix(st.M_q, st.f_q, st.u_q, st.m_q, delta)
        C_matrices.append(C_q)
        row_ents.append(precompute_row_entropies(C_q))

    cand_X = full_X[cand_idx]
    cand_regions = [survey.participants[i].bundesland for i in cand_idx]
    cand_answered = [int(np.sum(cand_X[r] != NA_CODE)) for r in range(len(cand_idx))]
    cand_anon = [survey.participants[i].anon_code for i in cand_idx]

    return FittedFoldModel(
        tau=tau,
        delta=delta,
        candidate_indices=cand_idx,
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
    user_gold_row: np.ndarray,
    reserved_qs: list[int],
    user_bundesland: str,
    answers_sig: str,
    insufficient_data: bool = False,
) -> dict[str, float]:
    """Compute posterior-weighted agreement, tie-averaged top-1 agreement, coverage, and region hit."""
    pw_scores: list[float] = []
    pw_covs: list[float] = []
    t1_scores: list[float] = []
    t1_covs: list[float] = []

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
    disp_scores: list[float] = []
    disp_covs: list[float] = []

    for q in reserved_qs:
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
    top_reg = max(reg_dist.items(), key=lambda kv: kv[1])[0] if reg_dist else "Unbekannt"
    reg_hit = 1.0 if (not insufficient_data and top_reg == user_bundesland and user_bundesland != "Unbekannt") else 0.0

    return {
        "pw_agreement": float(np.mean(pw_scores)) if pw_scores else float("nan"),
        "pw_coverage": float(np.mean(pw_covs)) if pw_covs else 0.0,
        "tie_top1_agreement": float(np.mean(t1_scores)) if t1_scores else float("nan"),
        "tie_top1_coverage": float(np.mean(t1_covs)) if t1_covs else 0.0,
        "disp_top1_agreement": float(np.mean(disp_scores)) if disp_scores else float("nan"),
        "disp_top1_coverage": float(np.mean(disp_covs)) if disp_covs else 0.0,
        "region_hit": reg_hit,
        "abstained": 1.0 if insufficient_data else 0.0,
    }


def _replay_user_adaptive(
    survey: FormSurvey,
    model: FittedFoldModel,
    user_idx: int,
    askable_qs: list[int],
    max_steps: int = MAX_STEPS,
    enable_stopping: bool = False,
) -> tuple[np.ndarray, int, int, str | None, bool, str, dict[str, int]]:
    """Simulate a quiz session for held-out user `user_idx` using their real text."""
    n_cand = len(model.candidate_indices)
    p = np.full(n_cand, 1.0 / n_cand, dtype=np.float64)
    remaining = list(askable_qs)
    steps = 0
    recognized = 0
    sig_parts: list[str] = []
    match_stats = {"exact": 0, "fuzzy": 0, "ambig": 0, "unrec": 0}
    stop_reason: str | None = None
    insufficient = False

    while remaining and steps < max_steps:
        # Select question maximizing EIG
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

        p, was_rec = update_posterior(p, model.candidate_X[:, best_q], model.C_matrices[best_q], obs_y)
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
    for q in chosen:
        raw_text = survey.model_answers[user_idx][q]
        obs_y, _ = model.matchers[q].match(raw_text)
        sig_parts.append(f"{q}:{obs_y}")
        p, _ = update_posterior(p, model.candidate_X[:, q], model.C_matrices[q], obs_y)
    return p, "|".join(sig_parts)


def run_nested_cv(
    survey: FormSurvey,
    tau_grid: tuple[float, ...] = (0.15, 0.20, 0.25),
    delta_grid: tuple[float, ...] = (0.05, 0.15, 0.30),
    min_answered_ratio: float = 0.60,
    n_outer_folds: int = 5,
    n_random_draws: int = 5,
    seed: int = 42,
) -> dict[str, object]:
    """Run leakage-free nested 5-fold participant CV comparing Adaptive EIG vs. Random-10."""
    n_total = len(survey.participants)
    n_q = len(survey.questions)
    # Use R_eval=15 for FB1 (41 qs), R_eval=10 for FB2 (26 qs) so >=10 askable + R_eval fit cleanly
    r_eval = 15 if n_q >= 30 else 10
    min_user_answered = MAX_STEPS + r_eval

    # Stratify outer folds by Bundesland
    region_to_int = {r: i for i, r in enumerate(sorted({p.bundesland for p in survey.participants}))}
    region_labels = [region_to_int[p.bundesland] for p in survey.participants]
    outer_folds = stratified_fold_indices(region_labels, n_folds=n_outer_folds, seed=seed)

    fold_chosen_params: list[dict[str, float]] = []
    exp_a_adaptive: list[dict[str, float]] = []
    exp_a_random: list[dict[str, float]] = []
    exp_b_live: list[dict[str, float]] = []
    exp_b_steps: list[int] = []
    stop_reason_counts: dict[str, int] = {}
    match_totals = {"exact": 0, "fuzzy": 0, "ambig": 0, "unrec": 0}
    excluded_users = 0
    evaluated_users = 0

    for fold in range(n_outer_folds):
        train_idx = [i for i, f in enumerate(outer_folds) if f != fold]
        test_idx = [i for i, f in enumerate(outer_folds) if f == fold]

        # Inner 80/20 stratified validation split within train_idx for (tau, delta) tuning
        tr_reg_labels = [region_labels[i] for i in train_idx]
        inner_folds = stratified_fold_indices(tr_reg_labels, n_folds=5, seed=seed + 100 + fold)
        inner_tr = [train_idx[k] for k, f in enumerate(inner_folds) if f != 0]
        inner_val = [train_idx[k] for k, f in enumerate(inner_folds) if f == 0]

        best_score = -1.0
        best_pair = (tau_grid[len(tau_grid) // 2], delta_grid[len(delta_grid) // 2])

        for tau in tau_grid:
            cl_in, ma_in, st_in, full_X_in = _fit_fold_base(survey, inner_tr, tau=tau, seed=seed + fold)
            for delta in delta_grid:
                inner_model = _build_fold_model(
                    survey, inner_tr, tau, delta, min_answered_ratio, cl_in, ma_in, st_in, full_X_in
                )
                scores: list[float] = []
                # Sample up to 120 inner-val users for snappy inner tuning
                for u_idx in inner_val[:120]:
                    answered_qs = [q for q in range(n_q) if full_X_in[u_idx, q] != NA_CODE]
                    if len(answered_qs) < min_user_answered:
                        continue
                    rng_u = np.random.default_rng(seed + u_idx * 31)
                    perm = rng_u.permutation(answered_qs).tolist()
                    reserved = perm[:r_eval]
                    askable = perm[r_eval:]
                    p_u, _, _, _, _, sig_u, _ = _replay_user_adaptive(
                        survey, inner_model, u_idx, askable, max_steps=MAX_STEPS, enable_stopping=False
                    )
                    res = _score_reserved(
                        p_u, inner_model, full_X_in[u_idx], reserved, survey.participants[u_idx].bundesland, sig_u
                    )
                    if not np.isnan(res["pw_agreement"]):
                        scores.append(res["pw_agreement"])
                mean_sc = float(np.mean(scores)) if scores else 0.0
                if mean_sc > best_score:
                    best_score = mean_sc
                    best_pair = (tau, delta)

        best_tau, best_delta = best_pair
        fold_chosen_params.append({"fold": fold, "tau": best_tau, "delta": best_delta, "inner_pw": round(best_score, 4)})

        # Fit outer fold model strictly on train_idx with winning (best_tau, best_delta)
        cl_out, ma_out, st_out, full_X_out = _fit_fold_base(survey, train_idx, tau=best_tau, seed=seed + 1000 + fold)
        outer_model = _build_fold_model(
            survey, train_idx, best_tau, best_delta, min_answered_ratio, cl_out, ma_out, st_out, full_X_out
        )

        # Replay each held-out user in test_idx
        for u_idx in test_idx:
            answered_qs = [q for q in range(n_q) if full_X_out[u_idx, q] != NA_CODE]
            if len(answered_qs) < min_user_answered:
                excluded_users += 1
                continue
            evaluated_users += 1

            rng_u = np.random.default_rng(seed + u_idx * 97 + 13)
            perm = rng_u.permutation(answered_qs).tolist()
            reserved = perm[:r_eval]
            askable = perm[r_eval:]
            u_reg = survey.participants[u_idx].bundesland

            # Experiment A: Fixed-10 Adaptive EIG
            p_ad, _, _, _, _, sig_ad, m_stats = _replay_user_adaptive(
                survey, outer_model, u_idx, askable, max_steps=MAX_STEPS, enable_stopping=False
            )
            for k, v in m_stats.items():
                match_totals[k] += v
            exp_a_adaptive.append(
                _score_reserved(p_ad, outer_model, full_X_out[u_idx], reserved, u_reg, sig_ad)
            )

            # Experiment A: Random-10 (averaged over n_random_draws seeded draws)
            rand_draws = []
            for d in range(n_random_draws):
                rng_r = np.random.default_rng(seed + u_idx * 1009 + d * 17)
                p_rd, sig_rd = _replay_user_random(survey, outer_model, u_idx, askable, rng_r, max_steps=MAX_STEPS)
                rand_draws.append(
                    _score_reserved(p_rd, outer_model, full_X_out[u_idx], reserved, u_reg, sig_rd)
                )
            exp_a_random.append(
                {
                    k: float(np.nanmean([rd[k] for rd in rand_draws]))
                    for k in rand_draws[0].keys()
                }
            )

            # Experiment B: Live-Policy Adaptive EIG with stopping rules
            p_lv, steps_lv, _, reason_lv, insuff_lv, sig_lv, _ = _replay_user_adaptive(
                survey, outer_model, u_idx, askable, max_steps=MAX_STEPS, enable_stopping=True
            )
            exp_b_steps.append(steps_lv)
            r_key = reason_lv or "unknown"
            stop_reason_counts[r_key] = stop_reason_counts.get(r_key, 0) + 1
            exp_b_live.append(
                _score_reserved(
                    p_lv,
                    outer_model,
                    full_X_out[u_idx],
                    reserved,
                    u_reg,
                    sig_lv,
                    insufficient_data=insuff_lv,
                )
            )

    def _agg(records: list[dict[str, float]]) -> dict[str, float]:
        if not records:
            return {}
        return {
            k: round(float(np.nanmean([r[k] for r in records])), 4)
            for k in records[0].keys()
        }

    # Select consensus (tau, delta) by median across outer folds
    selected_tau = float(np.median([p["tau"] for p in fold_chosen_params]))
    selected_delta = float(np.median([p["delta"] for p in fold_chosen_params]))

    ad_agg = _agg(exp_a_adaptive)
    rd_agg = _agg(exp_a_random)
    lv_agg = _agg(exp_b_live)

    return {
        "form": survey.form,
        "nParticipants": n_total,
        "nQuestions": n_q,
        "rEval": r_eval,
        "minUserAnswered": min_user_answered,
        "evaluatedUsers": evaluated_users,
        "excludedUsers": excluded_users,
        "minCandidateAnsweredRatio": min_answered_ratio,
        "foldChosenParams": fold_chosen_params,
        "selectedParams": {
            "tau": selected_tau,
            "delta": selected_delta,
        },
        "matcherReplayStats": match_totals,
        "experimentA_AdaptiveFixed10": ad_agg,
        "experimentA_RandomFixed10": rd_agg,
        "experimentA_GainAdaptiveMinusRandom": {
            k: round(ad_agg.get(k, 0.0) - rd_agg.get(k, 0.0), 4)
            for k in ("pw_agreement", "tie_top1_agreement", "disp_top1_agreement", "region_hit")
        },
        "experimentB_LiveStopping": {
            **lv_agg,
            "meanSteps": round(float(np.mean(exp_b_steps)), 3) if exp_b_steps else 0.0,
            "meanStepsSaved": round(MAX_STEPS - float(np.mean(exp_b_steps)), 3) if exp_b_steps else 0.0,
            "stopReasons": dict(sorted(stop_reason_counts.items())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run nested 5-fold CV for FB1 and FB2.")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--stimuli-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--forms", nargs="+", default=["FB1", "FB2"])
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    secret_key = load_or_create_alias_key(args.out / "alias.key")

    report: dict[str, object] = {}
    for form in args.forms:
        survey = load_form_survey(form, args.data_dir, args.stimuli_dir, secret_key)
        res = run_nested_cv(survey)
        report[form] = res
        print(f"\n=== CV Summary: {form} ===")
        print(f"  Evaluated users: {res['evaluatedUsers']} (excluded: {res['excludedUsers']})")
        print(f"  Selected params: {res['selectedParams']}")
        print(f"  Exp A Adaptive-10: {res['experimentA_AdaptiveFixed10']}")
        print(f"  Exp A Random-10:   {res['experimentA_RandomFixed10']}")
        print(f"  Delta (Ad - Rand): {res['experimentA_GainAdaptiveMinusRandom']}")
        print(f"  Exp B Live-Stop:   {res['experimentB_LiveStopping']}")

    out_path = args.out / "cv_report.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    print(f"\nWrote CV report to {out_path}")


if __name__ == "__main__":
    main()
