"""Survey CSV + stimuli directory loader with PII sanitization and anonymization."""

from __future__ import annotations

import csv
import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from .geography import (
    map_plz_to_bundesland,
    parse_birth_decade,
    sanitize_dialect_name,
    sanitize_ort,
    sanitize_plz,
)
from .sentence_extract import extract_sentence_verb, make_single_word_prompt

STIMULI_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
FB2_TYPO_QUESTIONS = {"Fr7", "Fr8", "Fr24", "Fr32", "Fr40"}


@dataclass(frozen=True)
class QuestionMeta:
    form: str
    question_id: str  # e.g. "FB1:Fr11"
    fr_num: str  # e.g. "Fr11"
    variable: str  # Zielvariable
    raw_text: str  # Original Stimulus_Text
    prompt_text: str  # Clean UI prompt (single-word prompt for sentence items)
    image: str  # Public URL path, e.g. "/stimuli/Fr11.jpg"
    data_column: str  # Actual CSV column name in Datenbasis
    is_sentence_prompt: bool


@dataclass(frozen=True)
class ParticipantMeta:
    participant_idx: int
    source_id: str  # Internal only (never exported)
    anon_code: str  # Keyed HMAC alias
    bundesland: str
    ort: str | None
    plz: str | None
    dialect_name: str | None
    birth_decade: str | None


@dataclass
class FormSurvey:
    form: str
    questions: list[QuestionMeta]
    participants: list[ParticipantMeta]
    # raw_answers[participant_idx][question_idx] = raw cell text
    raw_answers: list[list[str]]
    # model_answers[participant_idx][question_idx] = text fed to matcher/clustering (verb-extracted for sentence items)
    model_answers: list[list[str]]
    audit: dict[str, object] = field(default_factory=dict)


def load_or_create_alias_key(key_path: Path) -> bytes:
    """Load or atomically create a 32-byte private HMAC key for reproducible anonymization."""
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.exists():
        data = key_path.read_bytes()
        if len(data) != 32:
            raise ValueError(f"Invalid alias key length at {key_path}: expected 32 bytes")
        return data
    key = secrets.token_bytes(32)
    tmp_path = key_path.with_suffix(".tmp")
    tmp_path.write_bytes(key)
    os.chmod(tmp_path, 0o600)
    tmp_path.replace(key_path)
    return key


def make_anon_code(form: str, source_id: str, secret_key: bytes) -> str:
    digest = hmac.new(secret_key, f"{form}:{source_id}".encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{form}-{digest[:12]}"


def _index_stimuli(stimuli_dir: Path) -> dict[str, str]:
    """Return lowercase-stem -> filename mapping for all image files in stimuli_dir."""
    index: dict[str, str] = {}
    for entry in sorted(stimuli_dir.iterdir()):
        if not entry.is_file():
            continue
        if entry.suffix.lower() not in STIMULI_EXTENSIONS:
            continue
        if entry.name.lower() == "fixture.png":
            continue
        index[entry.stem.lower()] = entry.name
    return index


def _sort_fr_key(fr_num: str) -> tuple[int, str]:
    digits = "".join(ch for ch in fr_num if ch.isdigit())
    return (int(digits) if digits else 9999, fr_num)


def load_form_survey(
    form: str,
    data_dir: Path,
    stimuli_dir: Path,
    secret_key: bytes,
) -> FormSurvey:
    """Load one survey form (FB1 or FB2), retaining only questions backed by stimuli/ images and data."""
    if form == "FB1":
        q_csv = data_dir / "export - Fragecodes_Variablen_FB1.csv"
        d_csv = data_dir / "export - LexAT-Datenbasis_FB1.csv"
        dialect_name_col = "Letzte1a"
    elif form == "FB2":
        q_csv = data_dir / "export - Fragecodes_Variablen_FB2.csv"
        d_csv = data_dir / "export - FB2_Datenbasis.csv"
        dialect_name_col = "Wie nennen Sie selbst Ihren Dialekt (Ihre Mundart)?"
    else:
        raise ValueError(f"Unsupported form: {form}")

    stimuli_map = _index_stimuli(stimuli_dir)

    with q_csv.open(encoding="utf-8-sig", newline="") as f:
        q_rows = list(csv.DictReader(f))
    with d_csv.open(encoding="utf-8-sig", newline="") as f:
        d_rows = list(csv.DictReader(f))

    if not d_rows:
        raise ValueError(f"Empty data CSV: {d_csv}")

    data_headers = {h.lower(): h for h in d_rows[0].keys() if h}

    questions: list[QuestionMeta] = []
    skipped_no_image: list[str] = []
    skipped_no_data: list[str] = []

    for q_row in sorted(q_rows, key=lambda r: _sort_fr_key((r.get("Fragenummer") or "").strip())):
        fr_num = (q_row.get("Fragenummer") or "").strip()
        if not fr_num:
            continue
        stem = f"{fr_num}_2".lower() if form == "FB2" else fr_num.lower()
        image_file = stimuli_map.get(stem)

        raw_suffix = (q_row.get("Antwortcode_Dialekt") or "").strip()
        if form == "FB2" and fr_num in FB2_TYPO_QUESTIONS:
            suffix = "[SQ004_SQ001]"
        else:
            suffix = raw_suffix or "[SQ004_SQ001]"

        data_col = data_headers.get((fr_num + suffix).lower())

        if not image_file:
            skipped_no_image.append(f"{form}:{fr_num}")
            continue
        if not data_col:
            skipped_no_data.append(f"{form}:{fr_num} (image={image_file})")
            continue

        raw_stimulus = (q_row.get("Stimulus_Text") or "").strip()
        is_sentence = "vollständigen satz" in raw_stimulus.lower()
        prompt_text = make_single_word_prompt(raw_stimulus, is_sentence)

        questions.append(
            QuestionMeta(
                form=form,
                question_id=f"{form}:{fr_num}",
                fr_num=fr_num,
                variable=(q_row.get("Zielvariable") or "").strip(),
                raw_text=raw_stimulus,
                prompt_text=prompt_text,
                image=f"/stimuli/{image_file}",
                data_column=data_col,
                is_sentence_prompt=is_sentence,
            )
        )

    participants: list[ParticipantMeta] = []
    raw_answers: list[list[str]] = []
    model_answers: list[list[str]] = []

    sanitized_pii_rows = 0
    invalid_birth_years = 0
    seen_ids: set[str] = set()

    for row_idx, d_row in enumerate(d_rows):
        source_id = (d_row.get("id") or str(row_idx + 1)).strip()
        if source_id in seen_ids:
            source_id = f"{source_id}_dup{row_idx}"
        seen_ids.add(source_id)

        plz_raw = (d_row.get("PLZ_Normalisiert") or "").strip()
        ort_raw = (d_row.get("Ortsname_Normalisiert") or "").strip()
        dname_raw = (d_row.get(dialect_name_col) or "").strip()
        year_raw = (d_row.get("Geburtsjahr") or "").strip()

        if "@" in plz_raw or "@" in ort_raw or "@" in dname_raw:
            sanitized_pii_rows += 1

        bundesland = map_plz_to_bundesland(plz_raw, ort_raw)
        plz = sanitize_plz(plz_raw)
        ort = sanitize_ort(ort_raw)
        dialect_name = sanitize_dialect_name(dname_raw)
        birth_decade = parse_birth_decade(year_raw)
        if year_raw and birth_decade is None:
            invalid_birth_years += 1

        p_raw: list[str] = []
        p_model: list[str] = []
        for q in questions:
            cell = (d_row.get(q.data_column) or "").strip()
            p_raw.append(cell)
            if cell and q.is_sentence_prompt:
                p_model.append(extract_sentence_verb(cell))
            else:
                p_model.append(cell)

        participants.append(
            ParticipantMeta(
                participant_idx=len(participants),
                source_id=source_id,
                anon_code=make_anon_code(form, source_id, secret_key),
                bundesland=bundesland,
                ort=ort,
                plz=plz,
                dialect_name=dialect_name,
                birth_decade=birth_decade,
            )
        )
        raw_answers.append(p_raw)
        model_answers.append(p_model)

    bundesland_counts: dict[str, int] = {}
    for p in participants:
        bundesland_counts[p.bundesland] = bundesland_counts.get(p.bundesland, 0) + 1

    audit: dict[str, object] = {
        "form": form,
        "respondents": len(participants),
        "usableQuestions": len(questions),
        "sentenceQuestions": [q.question_id for q in questions if q.is_sentence_prompt],
        "skippedNoImage": skipped_no_image,
        "skippedNoDataColumn": skipped_no_data,
        "sanitizedPiiRows": sanitized_pii_rows,
        "invalidBirthYears": invalid_birth_years,
        "bundeslandCounts": dict(sorted(bundesland_counts.items())),
    }

    return FormSurvey(
        form=form,
        questions=questions,
        participants=participants,
        raw_answers=raw_answers,
        model_answers=model_answers,
        audit=audit,
    )
