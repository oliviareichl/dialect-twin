"""Deterministic Austrian/German sentence-to-verb extractor for sentence-prompt items."""

from __future__ import annotations

import re
import unicodedata

# Matches the German survey instruction requesting a full sentence
_SENTENCE_INSTRUCTION_RE = re.compile(
    r"\s*\(Antworten Sie bitte in einem vollständigen Satz\.?\)\s*",
    re.IGNORECASE,
)

# Leading subject phrases commonly written in the 4 FB1 verb questions
_LEADING_SUBJECT_RE = re.compile(
    r"^(?:"
    r"(?:die|eine|de|a)\s+(?:person|frau|dame|oma|bäuerin|gärtnerin|mensch|figur|abbildung)"
    r"|(?:der|ein|da|a)\s+(?:mann|mensch|herr|bub|bua|person|gärtner|raucher)"
    r"|das\s+(?:mädchen|kind|weib|mädl|madl|mädle)"
    r"|sie|er|es|man|ma|i|ich|de|da|des|d['’]?\s*frau|d['’]?\s*person"
    r")\b[\s,]*",
    re.IGNORECASE,
)

# Separable German/Austrian verb prefixes that migrate to the end of V2 main clauses
_SEPARABLE_PREFIXES = {
    "aus",
    "us",
    "auf",
    "af",
    "ab",
    "ob",
    "zusammen",
    "zsam",
    "zsamm",
    "zsammen",
    "zam",
    "zamm",
    "zammen",
    "zaum",
    "zaumm",
    "z'sam",
    "z'samm",
    "z'am",
    "z'aum",
    "weg",
    "wek",
    "raus",
    "heraus",
    "aussa",
    "außa",
    "ausse",
    "auße",
    "ein",
    "ei",
    "an",
    "um",
    "ausn",
    "ausse",
}

# Filler / object tokens that carry no verb-lexeme signal for Fr2/Fr10/Fr29/Fr30
_STOP_OBJECTS = {
    "den", "der", "die", "das", "dem", "des", "de", "da", "d", "di",
    "ein", "eine", "einen", "einem", "einer", "a", "an", "am", "im", "in", "ins",
    "ihn", "ihm", "ihr", "es", "sich", "si", "se", "s", "mi", "mich",
    "mit", "von", "vom", "vor", "auf", "am", "beim", "im", "aus", "zu", "zum", "zur",
    "gerade", "grad", "grod", "groda", "da", "do", "dort", "hier", "jetzt", "etwas", "was", "wos",
    "ihren", "ihr", "ihre", "seinen", "sein", "seine",
    "nassen", "nasses", "nasse", "nassn", "nossn", "nossa",
    # Item-specific pictured objects (Fr2, Fr10, Fr29, Fr30)
    "fetzen", "fetzn", "fetz", "fetzl", "putzfetzen", "putzfetzn",
    "tuch", "tuach", "tiachl", "tüchl", "tüchle", "putztuch", "wischtuch", "geschirrtuch", "handtuch",
    "lappen", "lappn", "lumpen", "lumpn", "hadern", "hader", "hadan", "hodern", "hodan",
    "schwamm", "schwamml", "stoff", "gegenstand", "wasser", "wossa", "wäsche", "wesch",
    "boden", "bodn", "bodm", "fußboden", "fussboden", "zimmer", "küche", "stube", "hof", "straße",
    "besen", "besn", "beserl", "dreck", "schmutz", "staub", "brösel", "laub", "blätter",
    "unkraut", "unkrot", "unkrautl", "gras", "groß", "gros", "beet", "garten", "gartn", "blumen", "blumenbeet", "erde", "erdn",
    "zigarette", "zigarettn", "zigaretten", "tschick", "tschik", "tschigg", "tabak", "stummel", "glimmstängel",
    "händen", "händ", "hände", "hand",
}

# Explicit 3rd-person singular -> infinitive normalizations for common Austrian/German stems
# (only applied when the source cell was a conjugated sentence starting with a subject!)
_CONJUGATED_STEM_MAP = {
    "wringt": "wringen",
    "windet": "winden",
    "windt": "winden",
    "drückt": "drücken",
    "druckt": "drucken",
    "quetscht": "quetschen",
    "dreht": "drehen",
    "draht": "drahn",
    "kehrt": "kehren",
    "kiat": "kian",
    "feigt": "fegen",
    "fegt": "fegen",
    "wischt": "wischen",
    "putzt": "putzen",
    "jätet": "jäten",
    "jättet": "jäten",
    "jatet": "jaten",
    "zupft": "zupfen",
    "rupft": "rupfen",
    "reißt": "reißen",
    "reisst": "reißen",
    "zieht": "ziehen",
    "ziagt": "ziagn",
    "gartelt": "garteln",
    "gärtelt": "gärteln",
    "gärtnert": "gärtnern",
    "gräbt": "graben",
    "hackt": "hacken",
    "raucht": "rauchen",
    "racht": "rachn",
    "raukt": "rauka",
    "tschickt": "tschicken",
    "tschikt": "tschiken",
    "tschiggt": "tschiggen",
    "pafft": "paffen",
    "qualmt": "qualmen",
    "dampft": "dampfen",
    "schmökt": "schmöken",
    "brennt": "brennen",
}

# Auxiliary verbs when a respondent wrote "sie tut ...", "sie ist am ...", etc.
_AUXILIARIES = {"tut", "tuat", "duat", "ist", "is", "hat", "hot", "wird", "will", "kann", "macht", "mocht"}


def make_single_word_prompt(raw_stimulus_text: str, is_sentence_item: bool) -> str:
    """Convert a sentence-instruction stimulus prompt into a concise single-word/verb prompt."""
    cleaned = unicodedata.normalize("NFC", raw_stimulus_text or "").replace("\u00a0", " ")
    cleaned = _SENTENCE_INSTRUCTION_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if is_sentence_item and "(ein wort" not in cleaned.lower():
        return f"{cleaned} (Ein Wort / Verb in Ihrem Dialekt)"
    return cleaned


def _normalize_extracted_verb(verb: str, from_sentence: bool) -> str:
    """Normalize a 3rd-person singular verb extracted from a full sentence toward infinitive."""
    if not from_sentence:
        return verb
    if verb in _CONJUGATED_STEM_MAP:
        return _CONJUGATED_STEM_MAP[verb]
    # Check prefixed verb like "auswringt" or "zamkehrt"
    for prefix in sorted(_SEPARABLE_PREFIXES, key=len, reverse=True):
        if verb.startswith(prefix) and len(verb) > len(prefix) + 2:
            rest = verb[len(prefix):]
            if rest in _CONJUGATED_STEM_MAP:
                return prefix + _CONJUGATED_STEM_MAP[rest]
    # Conservative regular German 3sg -> infinitive fallback
    if len(verb) >= 5 and verb.endswith("et") and not verb.endswith("iet"):
        return verb[:-2] + "en"
    if len(verb) >= 5 and verb.endswith("elt"):
        return verb[:-1] + "n"
    if len(verb) >= 5 and verb.endswith("ert"):
        return verb[:-1] + "n"
    if len(verb) >= 5 and verb.endswith("t") and not verb.endswith(("st", "nt", "lt", "rt")):
        return verb[:-1] + "en"
    return verb


def extract_sentence_verb(raw_text: str) -> str:
    """Extract the core dialectal verb/phrase from a full-sentence survey response.

    Single-word dialect answers (e.g. 'zaumkehrn', 'uswinda', 'gartln', 'rachn') are returned
    with minimal whitespace/punctuation cleanup so dialectal phonology is fully preserved.
    """
    text = unicodedata.normalize("NFC", raw_text or "").replace("\u00a0", " ").strip()
    if not text:
        return ""

    # Preserve multi-answer separators by extracting each segment independently if comma/slash/oder
    if re.search(r"[,/;\n]|\s+oder\s+", text, re.IGNORECASE):
        parts = re.split(r"(?:[,/;\n]+|\s+oder\s+)", text, flags=re.IGNORECASE)
        extracted = [extract_sentence_verb(p) for p in parts]
        extracted = [p for p in extracted if p]
        return " / ".join(extracted)

    # Strip outer sentence punctuation
    cleaned = re.sub(r"^[\s.,!?;:\"'„“‚‘()\[\]-]+|[\s.,!?;:\"'„“‚‘()\[\]-]+$", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""

    tokens = cleaned.split(" ")
    if len(tokens) == 1:
        return cleaned

    # Check if this is a subject-led sentence ("Sie kehrt den Boden zam", "Die Person jätet Unkraut")
    without_subj = _LEADING_SUBJECT_RE.sub("", cleaned).strip()
    from_sentence = without_subj != cleaned
    if not without_subj:
        return cleaned

    words = [re.sub(r"^[^\wäöüßÄÖÜ'-]+|[^\wäöüßÄÖÜ'-]+$", "", w) for w in without_subj.split(" ")]
    words = [w for w in words if w]
    if not words:
        return cleaned

    lower_words = [w.lower() for w in words]

    # Case 1: Auxiliary construction ("sie tut unkraut zupfen" / "sie ist am rauchen")
    if from_sentence and lower_words[0] in _AUXILIARIES and len(lower_words) >= 2:
        # Take the final content word (infinitive/gerund) and optional separable prefix before it
        candidates = [w for w in lower_words[1:] if w not in _STOP_OBJECTS and w != "am"]
        if candidates:
            return candidates[-1]

    # Case 2: Main verb in V2 position + optional separable prefix at clause end
    if from_sentence:
        verb = lower_words[0]
        prefix = ""
        # Look for a separable prefix at the end (e.g. "wringt den fetzen aus" -> "auswringt")
        if len(lower_words) >= 2 and lower_words[-1] in _SEPARABLE_PREFIXES:
            prefix = lower_words[-1]
        elif len(lower_words) >= 3 and lower_words[-2] in _SEPARABLE_PREFIXES and lower_words[-1] in _STOP_OBJECTS:
            prefix = lower_words[-2]

        base = _normalize_extracted_verb(verb, from_sentence=True)
        if prefix and not base.startswith(prefix):
            return prefix + base
        return base

    # Case 3: Short verb phrase without explicit subject (e.g. "unkraut jäten", "den fetzen auswringen", "boden kehren")
    content = [w for w in lower_words if w not in _STOP_OBJECTS]
    if len(content) == 1:
        return content[0]
    if len(content) == 2 and content[0] in _SEPARABLE_PREFIXES:
        return content[0] + content[1]
    if len(content) == 2 and content[1] in _SEPARABLE_PREFIXES:
        return content[1] + content[0]
    if content:
        # Usually the verb is the final token in German infinitive phrases ("zigarette rauchen", "unkraut zupfen")
        return content[-1]

    return cleaned.lower()
