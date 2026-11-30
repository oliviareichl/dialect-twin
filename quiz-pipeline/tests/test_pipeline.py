"""Contract and invariant tests for the dialect_quiz Python pipeline."""

from __future__ import annotations

import math
from collections import Counter

import numpy as np

from dialect_quiz.calibration import (
    compose_channel_matrix,
    fit_matcher_channel,
    verify_channel_matrix,
)
from dialect_quiz.clustering import (
    cluster_question_answers,
    compute_pairwise_similarity_matrix,
    compute_similarity_diversity,
    precompute_question_dendrogram,
    select_per_question_clustering,
)
from dialect_quiz.constants import NA_CODE, fnv1a_32
from dialect_quiz.engine import (
    StoppingParams,
    entropy_bits,
    evaluate_stopping,
    expected_ig,
    precompute_row_entropies,
    rank_live_top_twins,
    update_posterior,
)
from dialect_quiz.geography import (
    is_suspicious_pii,
    map_plz_to_bundesland,
    parse_birth_decade,
    sanitize_dialect_name,
    sanitize_ort,
)
from dialect_quiz.pmi_align import PmiAlignmentModel
from dialect_quiz.sentence_extract import extract_sentence_verb, make_single_word_prompt
from dialect_quiz.text_matcher import (
    QuestionMatcher,
    SimilarityConfig,
    koelner_phonetik,
    normalize_dialect,
    split_normalized_segments,
)


def test_normalization_and_phonetics():
    assert normalize_dialect("  GIEßKANNE!! ") == "gießkanne"
    assert normalize_dialect("GROẞMUTTER") == "großmutter"
    assert normalize_dialect("gelbe\u00a0\u00a0Rübe") == "gelbe rübe"
    assert normalize_dialect("!!!") == ""

    assert koelner_phonetik("Müller-Lüdenscheidt") == "65752682"
    assert koelner_phonetik("Wikipedia") == "3412"
    assert koelner_phonetik("Breslau") == "1785"
    assert koelner_phonetik("12345") == ""
    assert koelner_phonetik("") == ""

    assert fnv1a_32("") == 0x811C9DC5
    assert fnv1a_32("foobar") == 0xBF9CF968


def test_order_invariant_matcher_and_umlaut_safety():
    raws = ["Erdapfel", "Erdapfel", "Kartoffel", "Kartoffel", "gelbe Rübe", "gelbe Rübe", "Böoder", "Böoder"]
    labels = [0, 0, 1, 1, 2, 2, 3, 3]
    matcher = QuestionMatcher.fit(raws, labels, num_variants=4)

    assert matcher.match("Erdapfel / Kartoffel")[0] == matcher.ambig_index
    assert matcher.match("Kartoffel / Erdapfel")[0] == matcher.ambig_index
    assert matcher.match("Erdapfel oder Kartoffel")[0] == matcher.ambig_index
    assert matcher.match("Kartoffel oder Erdapfel")[0] == matcher.ambig_index

    assert split_normalized_segments("gelbe Rübe") == ["gelbe rübe"]
    assert matcher.match("gelbe Rübe") == (2, True)

    assert split_normalized_segments("Böoder") == ["böoder"]
    assert matcher.match("Böoder") == (3, True)

    assert split_normalized_segments("saurer Rahm oder Schlagobers") == ["saurer rahm", "schlagobers"]

    assert matcher.match("")[0] == matcher.unrec_index
    assert matcher.match("!!!")[0] == matcher.unrec_index
    assert matcher.match("Erdapfel, Kartoffel, gelbe Rübe, Böoder")[0] == matcher.ambig_index


def test_empty_phonetic_fallback():
    raws = ["1234", "1234", "9999", "9999"]
    labels = [0, 0, 1, 1]
    matcher = QuestionMatcher.fit(raws, labels, num_variants=2)
    outcome, used_exact = matcher.match("1235")
    assert outcome == 0
    assert used_exact is False


def test_geography_and_pii_sanitization():
    assert map_plz_to_bundesland("1010") == "Wien"
    assert map_plz_to_bundesland("6890") == "Vorarlberg"
    assert map_plz_to_bundesland("9900") == "Tirol"
    assert map_plz_to_bundesland("5280") == "Oberösterreich"
    assert map_plz_to_bundesland("5020") == "Salzburg"
    assert map_plz_to_bundesland("2425") == "Burgenland"
    assert map_plz_to_bundesland("Wien") == "Wien"
    assert map_plz_to_bundesland("someone@oeaw.ac.at") == "Unbekannt"

    assert is_suspicious_pii("Bettina.Bader@oeaw.ac.at") is True
    assert sanitize_ort("Bettina.Bader@oeaw.ac.at") is None
    assert sanitize_ort("Lustenau") == "Lustenau"
    assert sanitize_dialect_name("Wälderisch") == "Wälderisch"
    assert sanitize_dialect_name("nein") is None
    assert parse_birth_decade("1998") == "1990er"
    assert parse_birth_decade("weiblich") is None


def test_sentence_verb_extraction():
    assert extract_sentence_verb("Sie wringt den Fetzen aus.") == "auswringen"
    assert extract_sentence_verb("Die Person kehrt zam.") == "zamkehren"
    assert extract_sentence_verb("Sie jätet Unkraut.") == "jäten"
    assert extract_sentence_verb("Sie tschickt.") == "tschicken"
    assert extract_sentence_verb("zaumkehrn") == "zaumkehrn"
    assert extract_sentence_verb("uswinda") == "uswinda"
    assert extract_sentence_verb("gartln") == "gartln"

    prompt = make_single_word_prompt(
        "Was macht die Person auf diesem Bild? (Antworten Sie bitte in einem vollständigen Satz.)",
        True,
    )
    assert "vollständigen Satz" not in prompt
    assert "Ein Wort" in prompt


def test_pmi_alignment_learns_austrian_correspondences_and_roundtrips():
    corpus = [
        Counter({"knöchel": 80, "knechl": 60, "knöchl": 50, "knechel": 30}),
        Counter({"mistkübel": 70, "mistkibl": 55, "mistkübl": 45}),
        Counter({"patschen": 60, "potschn": 50, "patschn": 40}),
        Counter({"hagebutte": 70, "hogebuttn": 40, "hagebuttn": 50}),
    ]
    model = PmiAlignmentModel.fit_from_corpus(corpus, n_iters=5)
    assert model.n_pairs_used > 0
    assert np.allclose(model.costs, model.costs.T, atol=1e-12)
    assert np.allclose(np.diag(model.costs), 0.0)
    assert abs(model.distance("knöchel", "knechl") - model.distance("knechl", "knöchel")) < 1e-12
    assert model.normalized_similarity("knöchel", "knöchel") == 1.0
    assert model.normalized_similarity("knöchel", "knechl") > model.normalized_similarity("knöchel", "xyzxyz")

    # Round-trip bundle serialization
    restored = PmiAlignmentModel.from_bundle_dict(model.to_bundle_dict())
    assert abs(restored.distance("mistkübel", "mistkibl") - model.distance("mistkübel", "mistkibl")) < 1e-5


def test_channel_calibration_invariants_including_zero_count_variant():
    raws = ["Ferkel"] * 12 + ["Ferkl"] * 8 + ["Schweinderl"] * 10 + ["Fadl"] * 10
    labels = [0] * 20 + [1] * 10 + [2] * 10
    stats = fit_matcher_channel(raws, labels, num_variants=4, n_folds=5, seed=7)
    assert np.all(stats.f_q > 0.0)
    _, C_q = compose_channel_matrix(stats.M_q, stats.f_q, stats.u_q, stats.m_q, delta=0.15)
    verify_channel_matrix(C_q, num_variants=4, u_q=stats.u_q, m_q=stats.m_q)


def test_exact_neutral_na_tempered_and_worked_fixture():
    p = np.array([1.0 / 3, 1.0 / 3, 1.0 / 3], dtype=np.float64)
    x_col = np.array([0, 1, NA_CODE], dtype=np.uint8)
    C = np.array(
        [
            [0.8, 0.1, 0.05, 0.05],
            [0.1, 0.8, 0.05, 0.05],
        ],
        dtype=np.float64,
    )
    row_ent = precompute_row_entropies(C)

    p_next, was_rec = update_posterior(p, x_col, C, 0, temperature=1.0)
    assert was_rec is True
    assert abs(p_next[0] - 16.0 / 27.0) < 1e-15
    assert abs(p_next[1] - 2.0 / 27.0) < 1e-15
    assert abs(p_next[2] - 1.0 / 3.0) < 1e-15

    # Tempered update preserves exact neutral-NA probability while softening concentration
    p_temp, was_rec_t = update_posterior(p, x_col, C, 0, temperature=2.0)
    assert was_rec_t is True
    assert abs(p_temp[2] - 1.0 / 3.0) < 1e-15
    assert p_temp[0] < p_next[0] and p_temp[1] > p_next[1]
    assert abs(float(p_temp.sum()) - 1.0) < 1e-14

    p_amb, rec_amb = update_posterior(p, x_col, C, 2, temperature=2.0)
    p_unr, rec_unr = update_posterior(p, x_col, C, 3, temperature=2.0)
    assert rec_amb is False and rec_unr is False
    assert np.array_equal(p_amb, p)
    assert np.array_equal(p_unr, p)

    ig = expected_ig(p, x_col, C, row_ent)
    h_qbar = -2 * 0.45 * math.log2(0.45) - 2 * 0.05 * math.log2(0.05)
    h_row = -0.8 * math.log2(0.8) - 0.1 * math.log2(0.1) - 2 * 0.05 * math.log2(0.05)
    exact_ig = (2.0 / 3.0) * (h_qbar - h_row)
    assert abs(ig - exact_ig) < 1e-12


def test_fast_ig_matches_brute_force_with_20pct_na():
    rng = np.random.default_rng(12345)
    N, V = 200, 6
    K = V + 2
    p = rng.dirichlet(np.ones(N))
    x_col = rng.integers(0, V, size=N, dtype=np.uint8)
    x_col[rng.random(N) < 0.20] = NA_CODE

    m_tilde = rng.dirichlet(np.ones(V), size=V)
    u_q, m_q = 0.08, 0.04
    C = np.empty((V, K), dtype=np.float64)
    C[:, :V] = (1.0 - u_q - m_q) * m_tilde
    C[:, V] = m_q
    C[:, V + 1] = u_q

    row_ent = precompute_row_entropies(C)
    fast_val = expected_ig(p, x_col, C, row_ent)

    answered = x_col != NA_CODE
    W_ans = float(p[answered].sum())
    pi = np.bincount(x_col[answered], weights=p[answered], minlength=V) / W_ans
    q_bar = pi @ C

    h_before = entropy_bits(p)
    exp_h_after = 0.0
    for y in range(K):
        p_after, _ = update_posterior(p, x_col, C, y)
        exp_h_after += float(q_bar[y]) * entropy_bits(p_after)
    brute_val = h_before - exp_h_after

    assert abs(fast_val - brute_val) < 1e-12


def test_region_guarded_stopping_and_insufficient_signal_override():
    sp = StoppingParams()
    p_unif = np.full(100, 0.01, dtype=np.float64)
    reg_uncertain = {"Wien": 0.5, "Tirol": 0.5}  # H = 1.0 bit > 0.65
    reg_clear = {"Tirol": 0.90, "Wien": 0.10}  # H = 0.469 bits <= 0.65

    # recognizedCount < 3 blocks early stop
    d1 = evaluate_stopping(p_unif, steps=6, recognized_count=2, has_unasked=True, max_ig=0.001, regional_dist=reg_clear, params=sp)
    assert d1.should_stop is False

    # High regional entropy blocks premature twin_converged even if top_prob >= 0.65
    p_conc = np.full(100, 0.30 / 99, dtype=np.float64)
    p_conc[0] = 0.70
    d_blocked = evaluate_stopping(p_conc, steps=6, recognized_count=4, has_unasked=True, max_ig=0.3, regional_dist=reg_uncertain, params=sp)
    assert d_blocked.should_stop is False

    # Same concentrated twin stops cleanly once regional entropy <= 0.65
    d_ok = evaluate_stopping(p_conc, steps=6, recognized_count=4, has_unasked=True, max_ig=0.3, regional_dist=reg_clear, params=sp)
    assert d_ok.should_stop is True
    assert d_ok.stop_reason == "twin_converged"

    # Global insufficient_signal override on max_steps
    d_insuff = evaluate_stopping(p_unif, steps=10, recognized_count=5, has_unasked=True, max_ig=0.1, regional_dist=reg_uncertain, params=sp)
    assert d_insuff.should_stop is True
    assert d_insuff.stop_reason == "insufficient_signal"
    assert d_insuff.insufficient_data is True


def test_per_question_tau_dendrogram_and_zero_leakage():
    answers = (
        ["Knöchel"] * 20
        + ["Knöchl"] * 15
        + ["Knöchi"] * 15
        + ["Fadl"] * 10
        + ["UniqueHeldOutWordXYZ"]
    )
    regions = np.array(
        ["Tirol"] * 20 + ["Kärnten"] * 15 + ["Wien"] * 15 + ["Steiermark"] * 10 + ["Wien"]
    )
    train_idx = list(range(60))
    dendro = precompute_question_dendrogram("FB1:Fr19", answers, train_indices=train_idx)
    cq = select_per_question_clustering(dendro, regions, policy="composite", sil_weight=0.30)

    assert "uniqueheldoutwordxyz" not in cq.spelling_to_variant
    assert cq.variant_codes[60] == NA_CODE
    assert len(cq.variants) >= 3
    assert 0.15 <= cq.selected_tau <= 0.40
    assert cq.train_ami_region > 0.5

    sim = compute_pairwise_similarity_matrix(["ferkel", "ferkl", "fadl"])
    rao, lc1, lc2 = compute_similarity_diversity(sim, np.array([10.0, 10.0, 10.0]))
    assert 0.0 < rao < 1.0
    assert 1.0 < lc2 <= lc1 <= 3.0


def test_deterministic_tie_breaker():
    p = np.array([0.4, 0.4 - 1e-13, 0.2], dtype=np.float64)
    ranked = rank_live_top_twins(p, [30, 40, 45], ["A", "B", "C"], "0:1", top_k=3)
    assert ranked[0] == 1
    assert ranked[1] == 0
    assert ranked[2] == 2
