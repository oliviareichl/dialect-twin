"""Fit production models for FB1 & FB2 and export runtime bundle + cross-language parity fixtures."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .analytics import compute_signature_words, compute_variable_redundancy, write_redundancy_csv
from .calibration import compose_channel_matrix, fit_matcher_channel
from .clustering import cluster_question_answers
from .constants import (
    DEFAULT_CLUSTER_THRESHOLD,
    DEFAULT_DELTA,
    MAX_STEPS,
    NA_CODE,
    SCHEMA_VERSION,
    fnv1a_32,
)
from .engine import (
    compute_regional_distribution,
    compute_regional_lift,
    evaluate_stopping,
    expected_ig,
    precompute_row_entropies,
    rank_live_top_twins,
    update_posterior,
)
from .io_adapter import FormSurvey, load_form_survey, load_or_create_alias_key
from .text_matcher import QuestionMatcher, koelner_phonetik, normalize_dialect, normalized_levenshtein


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_json(path: Path, payload: object) -> str:
    text = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    raw = (text + "\n").encode("utf-8")
    path.write_bytes(raw)
    return _sha256_bytes(raw)


def _write_cluster_audit(path: Path, survey: FormSurvey, clustered: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "question_id",
                "variable",
                "cluster_idx",
                "display_label",
                "total_count",
                "member_spellings",
            ]
        )
        for q_meta, cq in zip(survey.questions, clustered):
            for v_idx, (label, members) in enumerate(zip(cq.variants, cq.cluster_members)):
                total_c = sum(c for _, c in members)
                mem_str = "; ".join(f"{sp} ({c})" for sp, c in members[:15])
                writer.writerow([q_meta.question_id, q_meta.variable, v_idx, label, total_c, mem_str])


def _write_diversity_audit(path: Path, survey: FormSurvey, clustered: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "question_id",
                "variable",
                "n_variants",
                "rao_quadratic_entropy",
                "lc_diversity_q1",
                "lc_diversity_q2",
                "cluster_shannon_entropy_bits",
                "n_answered_single",
                "n_multi_conflict",
                "n_unassigned_tail",
            ]
        )
        for q_meta, cq in zip(survey.questions, clustered):
            writer.writerow(
                [
                    q_meta.question_id,
                    q_meta.variable,
                    len(cq.variants),
                    round(cq.rao_quadratic_entropy, 6),
                    round(cq.lc_diversity_q1, 4),
                    round(cq.lc_diversity_q2, 4),
                    round(cq.cluster_shannon_entropy, 4),
                    cq.n_answered_single,
                    cq.n_multi_conflict,
                    cq.n_unassigned_tail,
                ]
            )


def _export_form(
    survey: FormSurvey,
    tau: float,
    delta: float,
    min_answered_ratio: float,
    out_dir: Path,
    audit_dir: Path,
    seed: int = 42,
) -> tuple[dict[str, object], dict[str, object]]:
    """Fit full production model for one form and write questions/participants/answers artifacts."""
    n_total = len(survey.participants)
    n_q = len(survey.questions)

    clustered = []
    full_X = np.full((n_total, n_q), NA_CODE, dtype=np.uint8)
    for q_idx, q_meta in enumerate(survey.questions):
        col_texts = [survey.model_answers[i][q_idx] for i in range(n_total)]
        cq = cluster_question_answers(
            question_id=q_meta.question_id,
            model_answers=col_texts,
            train_indices=None,
            distance_threshold=tau,
        )
        clustered.append(cq)
        full_X[:, q_idx] = cq.variant_codes

    # Filter eligible twin pool by completeness ratio
    min_ans = int(math.ceil(min_answered_ratio * n_q))
    eligible_idx = [i for i in range(n_total) if int(np.sum(full_X[i] != NA_CODE)) >= min_ans]
    if len(eligible_idx) < 2:
        eligible_idx = list(range(n_total))

    X_elig = full_X[eligible_idx]
    elig_participants = [survey.participants[i] for i in eligible_idx]
    elig_regions = [p.bundesland for p in elig_participants]
    elig_answered = [int(np.sum(X_elig[r] != NA_CODE)) for r in range(len(eligible_idx))]

    # Calibrate C_q (OOF 5-fold on all labeled records) and fit 100% production matcher
    questions_payload: list[dict[str, object]] = []
    matchers: list[QuestionMatcher] = []
    C_matrices: list[np.ndarray] = []

    for q_idx, (q_meta, cq) in enumerate(zip(survey.questions, clustered)):
        col_texts = [survey.model_answers[i][q_idx] for i in range(n_total)]
        col_labels = [int(full_X[i, q_idx]) for i in range(n_total)]
        V = max(1, len(cq.variants))

        matcher = QuestionMatcher.fit(col_texts, col_labels, V)
        stats = fit_matcher_channel(col_texts, col_labels, V, n_folds=5, seed=seed + q_idx)
        _, C_q = compose_channel_matrix(stats.M_q, stats.f_q, stats.u_q, stats.m_q, delta)

        matchers.append(matcher)
        C_matrices.append(C_q)

        matcher_dict = matcher.to_bundle_dict()
        questions_payload.append(
            {
                "id": q_meta.question_id,
                "frNum": q_meta.fr_num,
                "variable": q_meta.variable,
                "text": q_meta.prompt_text,
                "rawText": q_meta.raw_text,
                "image": q_meta.image,
                "isSentencePrompt": q_meta.is_sentence_prompt,
                "V": V,
                "ambigIndex": V,
                "unrecIndex": V + 1,
                "variants": cq.variants,
                "exactLookup": matcher_dict["exactLookup"],
                "fuzzySpellings": matcher_dict["fuzzySpellings"],
                "C": C_q.tolist(),
                "diagnostics": {
                    "u_q": round(stats.u_q, 6),
                    "m_q": round(stats.m_q, 6),
                    "nValid": stats.n_valid,
                    "oofExactHits": stats.n_exact_hits,
                    "oofFuzzyHits": stats.n_fuzzy_hits,
                    "oofRecognizedCorrect": stats.n_recognized_correct,
                    "raoQuadraticEntropy": round(cq.rao_quadratic_entropy, 6),
                    "lcDiversityQ1": round(cq.lc_diversity_q1, 4),
                    "clusterEntropyBits": round(cq.cluster_shannon_entropy, 4),
                },
            }
        )

    # Offline analytics
    sig_words = compute_signature_words(
        X=X_elig,
        bundeslaender=elig_regions,
        question_ids=[q.question_id for q in survey.questions],
        variables=[q.variable for q in survey.questions],
        variants_per_q=[cq.variants for cq in clustered],
    )
    redundancy_rows = compute_variable_redundancy(X_elig, [q.question_id for q in survey.questions])

    # Regional prior shares on eligible pool
    prior_regions: dict[str, float] = {}
    n_elig = len(elig_participants)
    for r in elig_regions:
        prior_regions[r] = prior_regions.get(r, 0.0) + (1.0 / n_elig)
    prior_regions = dict(sorted(prior_regions.items()))

    participants_payload = {
        "form": survey.form,
        "count": n_elig,
        "nQuestions": n_q,
        "regionPriors": prior_regions,
        "participants": [
            {
                "anonCode": p.anon_code,
                "bundesland": p.bundesland,
                "ort": p.ort,
                "dialectName": p.dialect_name,
                "birthDecade": p.birth_decade,
                "answeredCount": elig_answered[r_idx],
                "signatureWords": [
                    {
                        "questionId": sw.question_id,
                        "variable": sw.variable,
                        "word": sw.word,
                        "lift": round(sw.lift, 3),
                        "regionalCount": sw.regional_count,
                    }
                    for sw in sig_words[r_idx]
                ],
            }
            for r_idx, p in enumerate(elig_participants)
        ],
    }

    # Write runtime bundle files
    q_file = f"{survey.form}.questions.json"
    p_file = f"{survey.form}.participants.json"
    u8_file = f"{survey.form}.answers.u8"

    q_sha = _write_json(out_dir / q_file, questions_payload)
    p_sha = _write_json(out_dir / p_file, participants_payload)
    u8_bytes = np.ascontiguousarray(X_elig, dtype=np.uint8).tobytes()
    (out_dir / u8_file).write_bytes(u8_bytes)
    u8_sha = _sha256_bytes(u8_bytes)

    # Write offline audit files
    _write_cluster_audit(audit_dir / f"clusters_audit_{survey.form}.csv", survey, clustered)
    _write_diversity_audit(audit_dir / f"variable_diversity_{survey.form}.csv", survey, clustered)
    write_redundancy_csv(redundancy_rows, audit_dir / f"variable_redundancy_{survey.form}.csv")
    (audit_dir / f"ingest_audit_{survey.form}.json").write_text(
        json.dumps(survey.audit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    form_manifest = {
        "form": survey.form,
        "nQuestions": n_q,
        "nParticipants": n_elig,
        "nSourceRespondents": n_total,
        "tau": tau,
        "delta": delta,
        "minAnsweredRatio": min_answered_ratio,
        "files": {
            "questions": {"path": q_file, "sha256": q_sha},
            "participants": {"path": p_file, "sha256": p_sha},
            "answers": {"path": u8_file, "sha256": u8_sha},
        },
    }

    runtime_refs = {
        "questions": questions_payload,
        "participants": participants_payload,
        "X": X_elig,
        "matchers": matchers,
        "C_matrices": C_matrices,
        "elig_regions": elig_regions,
        "elig_answered": elig_answered,
        "elig_anon_codes": [p.anon_code for p in elig_participants],
        "prior_regions": prior_regions,
    }
    return form_manifest, runtime_refs


def build_parity_fixtures(fb1_refs: dict[str, object]) -> dict[str, object]:
    """Generate cross-language Python <-> TypeScript parity fixtures."""
    norm_inputs = [
        "",
        "   ",
        "!!!",
        "Erdapfel",
        "  GIEßKANNE!! ",
        "GROẞMUTTER",
        "gelbe\u00a0\u00a0Rübe",
        "Knöchi...",
        "Böoder",
        "saurer Rahm oder Schlagobers",
        "Erdapfel / Kartoffel",
        "12345",
        "Tschick-Stummel",
        "O'zapft",
    ]
    norm_cases = [
        {
            "input": s,
            "normalized": normalize_dialect(s),
            "phonetic": koelner_phonetik(normalize_dialect(s)),
            "fnv1a": fnv1a_32(s),
        }
        for s in norm_inputs
    ]

    lev_pairs = [
        ("", ""),
        ("ferkel", "ferkel"),
        ("ferkel", "ferkl"),
        ("knöchel", "knöchi"),
        ("gießkanne", "giaßkandl"),
        ("tschick", "tschigg"),
        ("süüli", "sühle"),
        ("auswringen", "auswinden"),
    ]
    lev_cases = [
        {"a": a, "b": b, "sim": normalized_levenshtein(a, b)} for a, b in lev_pairs
    ]

    # Pick a rich FB1 question (prefer FERKEL or first multi-variant question)
    questions = fb1_refs["questions"]
    matchers: list[QuestionMatcher] = fb1_refs["matchers"]
    q_idx = next((i for i, q in enumerate(questions) if q["variable"] == "FERKEL"), 0)
    q_data = questions[q_idx]
    matcher = matchers[q_idx]

    probe_inputs = [
        "",
        "???",
        "Ferkel",
        "Ferkl",
        "ferkll",
        "Schweinderl",
        "Fadl",
        "Ferkel / Schweinderl",
        "Schweinderl / Ferkel",
        "Ferkel oder Fadl",
        "Fadl oder Ferkel",
        "Ferkel, Schweinderl, Fadl, Sühle",
        "Böoder",
        "12345",
        "xyzxyzxyz",
    ]
    match_cases = []
    for inp in probe_inputs:
        outcome, exact = matcher.match(inp)
        match_cases.append({"input": inp, "outcome": outcome, "usedExact": exact})

    # 3-step live replay trace on FB1 production bundle
    X = fb1_refs["X"]
    C_mats = fb1_refs["C_matrices"]
    row_ents = [precompute_row_entropies(c) for c in C_mats]
    regions = fb1_refs["elig_regions"]
    answered = fb1_refs["elig_answered"]
    anon_codes = fb1_refs["elig_anon_codes"]
    prior_regions = fb1_refs["prior_regions"]

    n_cand = X.shape[0]
    p = np.full(n_cand, 1.0 / n_cand, dtype=np.float64)
    asked: set[int] = set()
    steps = 0
    recognized = 0
    sig_parts: list[str] = []
    trace = []

    for step_num in range(3):
        unasked = [i for i in range(len(questions)) if i not in asked]
        igs = [expected_ig(p, X[:, q], C_mats[q], row_ents[q]) for q in unasked]
        best_pos = int(np.argmax(igs))
        q_sel = unasked[best_pos]
        best_ig = float(igs[best_pos])
        asked.add(q_sel)

        # Feed deterministic sample answer from the question's variants
        sample_variant = step_num % len(questions[q_sel]["variants"])
        sample_text = questions[q_sel]["variants"][sample_variant]
        obs_y, _ = matchers[q_sel].match(sample_text)
        steps += 1
        sig_parts.append(f"{questions[q_sel]['id']}:{obs_y}")
        p, was_rec = update_posterior(p, X[:, q_sel], C_mats[q_sel], obs_y)
        if was_rec:
            recognized += 1

        reg_dist = compute_regional_distribution(p, regions)
        reg_lift = compute_regional_lift(reg_dist, prior_regions)
        top_twins = rank_live_top_twins(p, answered, anon_codes, "|".join(sig_parts), top_k=3)
        rem_igs = [expected_ig(p, X[:, q], C_mats[q], row_ents[q]) for q in range(len(questions)) if q not in asked]
        dec = evaluate_stopping(
            p=p,
            steps=steps,
            recognized_count=recognized,
            has_unasked=bool(rem_igs),
            max_ig=max(rem_igs) if rem_igs else 0.0,
            regional_dist=reg_dist,
            max_steps=MAX_STEPS,
        )

        trace.append(
            {
                "step": steps,
                "selectedQuestionId": questions[q_sel]["id"],
                "selectedQuestionIg": best_ig,
                "inputText": sample_text,
                "outcome": obs_y,
                "recognizedCount": recognized,
                "entropyReduction": dec.entropy_reduction,
                "shouldStop": dec.should_stop,
                "stopReason": dec.stop_reason,
                "topTwins": [
                    {"anonCode": anon_codes[idx], "prob": float(p[idx])} for idx in top_twins
                ],
                "regionalDistribution": reg_dist,
                "regionalLift": reg_lift,
            }
        )

    return {
        "schemaVersion": SCHEMA_VERSION,
        "normalizationAndPhonetics": norm_cases,
        "levenshtein": lev_cases,
        "matcherFixture": {
            "form": "FB1",
            "questionId": q_data["id"],
            "cases": match_cases,
        },
        "engineTrace": {
            "form": "FB1",
            "steps": trace,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export production bundles for FB1 and FB2.")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--stimuli-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--audit-dir", type=Path, required=True)
    parser.add_argument("--cv-report", type=Path, default=None)
    parser.add_argument("--min-answered-ratio", type=float, default=0.60)
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    args.audit_dir.mkdir(parents=True, exist_ok=True)
    secret_key = load_or_create_alias_key(args.audit_dir / "alias.key")

    cv_data: dict[str, dict] = {}
    if args.cv_report and args.cv_report.exists():
        cv_data = json.loads(args.cv_report.read_text(encoding="utf-8"))

    forms_manifest: dict[str, object] = {}
    fb1_refs: dict[str, object] | None = None

    for form in ("FB1", "FB2"):
        survey = load_form_survey(form, args.data_dir, args.stimuli_dir, secret_key)
        params = cv_data.get(form, {}).get("selectedParams", {})
        tau = float(params.get("tau", DEFAULT_CLUSTER_THRESHOLD))
        delta = float(params.get("delta", DEFAULT_DELTA))
        fm, refs = _export_form(
            survey=survey,
            tau=tau,
            delta=delta,
            min_answered_ratio=args.min_answered_ratio,
            out_dir=args.out,
            audit_dir=args.audit_dir,
        )
        forms_manifest[form] = fm
        if form == "FB1":
            fb1_refs = refs
        print(
            f"Exported {form}: {fm['nQuestions']} questions, {fm['nParticipants']} eligible twins "
            f"(tau={tau}, delta={delta})"
        )

    assert fb1_refs is not None
    parity = build_parity_fixtures(fb1_refs)
    parity_sha = _write_json(args.out / "parity_fixtures.json", parity)

    content_hash = _sha256_bytes(
        json.dumps(forms_manifest, sort_keys=True).encode("utf-8")
    )[:16]
    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "version": content_hash,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "maxSteps": MAX_STEPS,
        "forms": forms_manifest,
        "parityFixtures": {"path": "parity_fixtures.json", "sha256": parity_sha},
    }
    (args.out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote bundle manifest version={content_hash} to {args.out / 'manifest.json'}")


if __name__ == "__main__":
    main()
