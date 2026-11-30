# Dialect Quiz Pipeline (`quiz-pipeline`)

Offline Python preprocessing, blended-similarity clustering, two-channel calibration, nested cross-validation, and versioned bundle export for the Austrian **Digital Dialect Twin** adaptive quiz ([`dialect-twin`](../dialect-twin)).

## Overview

Given raw free-text responses from Austrian lexicographical surveys (`FB1` and `FB2`) and a folder of stimulus images, this pipeline:

1. **Ingests & sanitizes** survey CSVs, matching only variables backed by both a stimulus image and a response column (`FB1`: 41 items / 1,925 respondents; `FB2`: 26 items / 1,950 respondents).
2. **Anonymizes participants** with a private HMAC-SHA256 key (`alias.key`), maps 4-digit Austrian `PLZ_Normalisiert` values to Austrian Bundesländer (including cross-border postal exceptions such as Osttirol `99xx`, Vorarlberg `67xx–69xx`, and Braunau/Mondsee `5xxx`), and strips PII/corrupted metadata rows.
3. **Extracts dialectal verbs** from full-sentence survey responses on sentence-prompt items (`FB1:Fr2`, `FB1:Fr10`, `FB1:Fr29`, `FB1:Fr30`) while preserving single-word dialect forms verbatim.
4. **Induces Austrian phonetic distances** via Wieling, Margaretha & Nerbonne (2012) iterative diagonal-exclusive PMI-weighted alignment (`pmi_align.py`) directly from training-fold spelling pairs.
5. **Clusters spelling variants per question** using fast dendrogram-based per-question `tau_q` selection (regionally-guarded weighted Silhouette / composite `AMI + wSil`) on blended orthographic, phonetic, and PMI similarity.
6. **Calibrates two-channel observation matrices** $C_q = B_q M_q$ via leakage-free 5-fold out-of-fold replay ($M_q$ matcher confusion + constant `AMBIG`/`UNREC` columns; $B_q$ intra-speaker variation smoothing) with posterior tempering ($1/T$) and region-guarded early stopping.
7. **Computes offline analytics**: Rao's Quadratic Entropy & Leinster–Cobbold effective diversity, pairwise-complete `AMI`/`NMI` variable redundancy, learned Austrian PMI sound correspondences, and Weighted PMI regional signature words.
8. **Validates & tunes via parallel Optuna nested 5-fold CV** (`joblib` + Optuna TPE sampler) comparing Adaptive Expected Information Gain (EIG) against Random-10 on held-out unasked items using granularity-invariant metrics (`reserved_text_sim`, exact Bundesland accuracy, and regional log-loss).
9. **Exports a checksummed runtime bundle** (`manifest.json`, `*.questions.json`, `*.participants.json`, `*.answers.u8`, `*.pmi.json`, and `parity_fixtures.json`) consumed directly by the Nuxt/Nitro server.

## Project Structure

```text
quiz-pipeline/
├── pyproject.toml
├── .gitignore
├── src/dialect_quiz/
│   ├── constants.py          # Shared math/matcher/stopping constants, xlog2, FNV-1a
│   ├── geography.py          # Austrian PLZ -> Bundesland mapping & PII sanitization
│   ├── sentence_extract.py   # Deterministic Austrian/German sentence-to-verb extractor
│   ├── io_adapter.py         # Image-driven CSV loader & keyed HMAC anonymization
│   ├── pmi_align.py          # Wieling et al. (2012) iterative DE-PMI phonetic alignment
│   ├── text_matcher.py       # Normalization, Kölner Phonetik, Levenshtein, PMI blend, QuestionMatcher
│   ├── clustering.py         # Fast dendrogram per-question tau_q clustering & diversity metrics
│   ├── calibration.py        # 5-fold OOF two-channel calibration (C_q = B_q @ M_q)
│   ├── engine.py             # Reference tempered neutral-NA Bayesian updater, EIG, region-guarded stopping
│   ├── analytics.py          # Pairwise AMI/NMI redundancy & Weighted PMI signature words
│   ├── validate.py           # Parallel Optuna nested 5-fold CV CLI (Adaptive EIG vs. Random-10)
│   └── export_bundle.py      # Production bundle, PMI matrix & parity fixture exporter CLI
└── tests/
    └── test_pipeline.py      # Unit and mathematical-invariant pytest suite
```

## Requirements

- Python `>= 3.9` (tested on Python 3.9 and 3.12)
- Dependencies installed via `pyproject.toml`: `numpy`, `scipy`, `scikit-learn`, `rapidfuzz`, `joblib`, `optuna`, and `pytest` (dev)

## Installation

Create an isolated virtual environment inside `quiz-pipeline/` so pipeline dependencies stay separate from the system Python:

```bash
python3 -m venv quiz-pipeline/.venv
```

- `-m venv`: Runs Python's built-in virtual environment module to create `quiz-pipeline/.venv`.

Install the package in editable mode together with development/test dependencies:

```bash
quiz-pipeline/.venv/bin/python -m pip install -e "quiz-pipeline[dev]"
```

- `-m pip install`: Invokes `pip` tied specifically to the virtual environment interpreter.
- `-e "quiz-pipeline[dev]"`: Installs `dialect-quiz` in editable mode along with the `[dev]` extra (`pytest`).

## Expected Inputs

By default, the pipeline reads from two directories supplied via CLI arguments:

- **`--data-dir`** (survey CSV exports):
  - `export - Fragecodes_Variablen_FB1.csv`
  - `export - LexAT-Datenbasis_FB1.csv`
  - `export - Fragecodes_Variablen_FB2.csv`
  - `export - FB2_Datenbasis.csv`
- **`--stimuli-dir`** (stimulus images):
  - `Fr<n>.jpg` (or `.jpeg`/`.png`/`.webp`) for `FB1` questions
  - `Fr<n>_2.jpg` (or `.jpeg`/`.png`/`.webp`) for `FB2` questions

Only variables with **both** a stimulus image in `--stimuli-dir` and a corresponding dialect column in the survey CSV are included.

## Usage

### 1. Run Nested 5-Fold Cross-Validation

Evaluate Adaptive EIG against Random-10 on held-out participants and tune `(tau, delta)` without data leakage:

```bash
quiz-pipeline/.venv/bin/python -m dialect_quiz.validate \
  --data-dir ../data \
  --stimuli-dir ../stimuli \
  --out quiz-pipeline/output \
  --optuna-trials 20 \
  --n-jobs -1
```

- `-m dialect_quiz.validate`: Executes the parallelized Optuna nested 5-fold cross-validation module.
- `--data-dir`: Path to the folder containing the four survey CSV files.
- `--stimuli-dir`: Path to the folder containing the stimulus images.
- `--out`: Output directory where `cv_report.json` and the private `alias.key` are written.
- `--optuna-trials` _(optional)_: Number of Optuna TPE hyperparameter trials per outer fold (default: `20`).
- `--n-jobs` _(optional)_: Number of parallel `joblib` workers across outer folds (`-1` uses all available CPU cores).
- `--no-pmi` _(optional)_: Disables Wieling PMI alignment induction (`pmiWeight = 0.0`).
- `--forms` _(optional)_: Space-separated list of forms to validate (defaults to `FB1 FB2`).

### 2. Export Production Bundles & Parity Fixtures

Fit production models on 100% of eligible respondents and export the versioned bundle directly into `dialect-twin/data/bundle/`:

```bash
quiz-pipeline/.venv/bin/python -m dialect_quiz.export_bundle \
  --data-dir data \
  --stimuli-dir stimuli \
  --out dialect-twin/data/bundle \
  --audit-dir quiz-pipeline/output \
  --cv-report quiz-pipeline/output/cv_report.json
```

- `-m dialect_quiz.export_bundle`: Runs the production bundle exporter.
- `--data-dir`: Path to the raw survey CSV files.
- `--stimuli-dir`: Path to the stimulus image directory.
- `--out`: Target directory for the runtime bundle loaded by Nitro on startup.
- `--audit-dir`: Private output directory for offline audit reports (`clusters_audit_*.csv`, `variable_diversity_*.csv`, `variable_redundancy_*.csv`, `ingest_audit_*.json`, and `alias.key`).
- `--cv-report` _(optional)_: Path to `cv_report.json` to load CV-tuned `(tau, delta)` hyperparameters (falls back to `tau=0.20, delta=0.15` if omitted).
- `--min-answered-ratio` _(optional)_: Minimum fraction of answered questions required for inclusion in the eligible twin pool (default: `0.60`).

## Exported Artifacts

### Runtime Bundle (`--out`, e.g. `dialect-twin/data/bundle/`)

| File                                              | Description                                                                                                                                                                          |
| ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `manifest.json`                                   | Schema version, content hash `version`, per-form stats, tuned `(tau, delta)`, and SHA-256 checksums for all bundle files.                                                            |
| `FB1.questions.json` / `FB2.questions.json`       | Ordered questions, single-word prompt text, stimulus image paths, variant labels, `exactLookup`, `fuzzySpellings`, and calibrated channel matrices `C`.                              |
| `FB1.participants.json` / `FB2.participants.json` | Anonymized eligible twin pool (`anonCode`, `bundesland`, sanitized `ort`, `dialectName`, `birthDecade`, `answeredCount`, up to 4 Weighted PMI `signatureWords`) and regional priors. |
| `FB1.answers.u8` / `FB2.answers.u8`               | Row-major `uint8` variant matrix (`N × Q`, indexed as `i * Q + q`; `255` denotes missing/`NA`).                                                                                      |
| `FB1.pmi.json` / `FB2.pmi.json`                   | Learned Wieling et al. (2012) character substitution and gap cost tables (~4 KB each) when `pmiWeight > 0`.                                                                          |
| `parity_fixtures.json`                            | Golden test cases (normalization, Kölner Phonetik, FNV-1a, Levenshtein, PMI alignment, matcher cases, and a 3-step tempered live EIG trace) verified by the TypeScript test suite.   |

### Private Offline Audits (`--audit-dir`, gitignored)

- `cv_report.json`: Full nested 5-fold CV comparison (Adaptive-10 vs. Random-10 and live stopping policy).
- `clusters_audit_<FORM>.csv`: Inspectable cluster-to-spelling breakdown per variable.
- `variable_diversity_<FORM>.csv`: Rao's Quadratic Entropy, Leinster–Cobbold effective diversities ($q=1,2$), and cluster Shannon entropy per variable.
- `variable_redundancy_<FORM>.csv`: Pairwise-complete `AMI` and `NMI` across all unordered variable pairs.
- `ingest_audit_<FORM>.json`: Respondent counts, skipped questions, PII sanitization counts, and Bundesland distribution.
- `alias.key`: 32-byte private HMAC key used to generate reproducible anonymized `anonCode` IDs. **Never commit `alias.key` or raw survey CSVs to public repositories.**

## Running Tests

Run the Python unit and mathematical-invariant test suite (`pytest`):

```bash
quiz-pipeline/.venv/bin/python -m pytest -v quiz-pipeline/tests/test_pipeline.py
```

- `-m pytest`: Runs `pytest` using the virtual environment's installed packages.
- `-v`: Displays verbose per-test pass/fail status.

After exporting a bundle, verify Python ↔ TypeScript parity in `dialect-twin`:

```bash
pnpm --dir dialect-twin exec node --test tests/quiz-parity.test.ts
```

- `--dir dialect-twin`: Runs the command in the Nuxt app workspace.
- `exec node --test`: Executes Node's built-in test runner against `tests/quiz-parity.test.ts` using `parity_fixtures.json`.

## Methodology & References

- **Orthographic & Phonetic Similarity:** Blended $0.70 \cdot \text{NormLev}(a, b) + 0.30 \cdot \text{NormLev}(\operatorname{KP}(a), \operatorname{KP}(b))$ using [RapidFuzz `Levenshtein`](https://rapidfuzz.github.io/RapidFuzz/Usage/distance/Levenshtein.html) and Postel (1969) [Kölner Phonetik](https://de.wikipedia.org/wiki/K%C3%B6lner_Phonetik); informed by dialectometry work in Nerbonne & Heeringa (1997) and Heeringa (2004).
- **Hierarchical Variant Clustering:** Average-linkage clustering on precomputed dissimilarity $1 - S_q$ via [scikit-learn `AgglomerativeClustering`](https://scikit-learn.org/stable/modules/generated/sklearn.cluster.AgglomerativeClustering.html).
- **Similarity-Sensitive Diversity:** Rao's Quadratic Entropy (Rao 1982) and Leinster–Cobbold Effective Diversity (Leinster & Cobbold 2012, [DOI: 10.1890/10-2402.1](https://doi.org/10.1890/10-2402.1)).
- **Variable Redundancy:** Pairwise-complete chance-adjusted mutual information via [scikit-learn `adjusted_mutual_info_score`](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.adjusted_mutual_info_score.html) (Vinh, Epps & Bailey 2010, _JMLR_ 11, 2837–2854).
- **Adaptive Questioning:** Exact neutral-`NA` Bayesian posterior updates and $O(N + VK)$ Expected Information Gain $I(T; Y_q \mid \text{history})$ with early-stopping and `insufficient_signal` guardrails.
