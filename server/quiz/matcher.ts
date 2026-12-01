/**
 * Pure TypeScript dialect text normalization, Postel (1969) Kölner Phonetik, code-point
 * Levenshtein, Wieling et al. (2012) PMI-weighted Needleman-Wunsch alignment, FNV-1a, and
 * order-invariant multi-answer matcher.
 *
 * Mirrors `quiz-pipeline/src/dialect_quiz/text_matcher.py` and `pmi_align.py` bit-for-bit.
 */

export const NA_CODE = 255;
export const HOMOGRAPH_SENTINEL = -1;
export const LEV_WEIGHT = 0.7;
export const PHON_WEIGHT = 0.3;
export const PMI_WEIGHT = 0.0;
export const STR_SIM_CUTOFF = 0.4;
export const MIN_MATCH_SCORE = 0.55;
export const AMBIG_MARGIN = 0.05;
export const MAX_MULTI_SEGMENTS = 3;

// Unicode-safe cross-runtime multi-answer splitter (no \b)
export const MULTI_ANSWER_SPLIT_RE = /(?:[,/;\n]+|\s+oder\s+)/i;

const OUTER_PUNCT_RE = /^[^a-z0-9äöüß]+|[^a-z0-9äöüß]+$/g;
const MULTI_SPACE_RE = /\s+/g;
const NON_ASCII_LETTERS_RE = /[^a-z]/g;

const VOWELS = new Set(["a", "e", "i", "j", "o", "u", "y"]);
const DT_SET = new Set(["d", "t"]);
const CSZ_SET = new Set(["c", "s", "z"]);
const FVW_SET = new Set(["f", "v", "w"]);
const GKQ_SET = new Set(["g", "k", "q"]);
const SZ_SET = new Set(["s", "z"]);
const C_INIT_4 = new Set(["a", "h", "k", "l", "o", "q", "r", "u", "x"]);
const C_MID_4 = new Set(["a", "h", "k", "o", "q", "u", "x"]);
const CKQ_SET = new Set(["c", "k", "q"]);
const MN_SET = new Set(["m", "n"]);

const utf8Encoder = new TextEncoder();

export interface FuzzySpellingEntry {
	s: string;
	p: string;
	v: number;
}

export interface PmiModelJSON {
	alphabet: string[];
	costs: number[][];
	defaultCost: number;
}

export interface CompiledPmiModel {
	alphabet: string[];
	charToIdx: Map<string, number>;
	gapIdx: number;
	costs: number[][];
	defaultCost: number;
}

export interface SimilarityWeights {
	lev: number;
	phon: number;
	pmi: number;
}

export interface SimilarityConfig {
	weights: SimilarityWeights;
	pmiModel: CompiledPmiModel | null;
}

export interface MatcherData {
	V: number;
	ambigIndex: number;
	unrecIndex: number;
	exactLookup: Record<string, number>;
	fuzzySpellings: FuzzySpellingEntry[];
}

export interface MatchResult {
	outcome: number;
	usedExact: boolean;
}

export const DEFAULT_SIMILARITY_CONFIG: SimilarityConfig = {
	weights: { lev: LEV_WEIGHT, phon: PHON_WEIGHT, pmi: PMI_WEIGHT },
	pmiModel: null,
};

export function compilePmiModel(raw: PmiModelJSON): CompiledPmiModel {
	const charToIdx = new Map<string, number>();
	for (let i = 0; i < raw.alphabet.length; i++) {
		charToIdx.set(raw.alphabet[i]!, i);
	}
	return {
		alphabet: raw.alphabet,
		charToIdx,
		gapIdx: raw.alphabet.length,
		costs: raw.costs,
		defaultCost: raw.defaultCost,
	};
}

export function pmiDistance(a: string, b: string, model: CompiledPmiModel): number {
	if (a === b) return 0;
	const ca = Array.from(a);
	const cb = Array.from(b);
	const lenA = ca.length;
	const lenB = cb.length;
	if (lenA === 0 && lenB === 0) return 0;

	const { charToIdx, costs, gapIdx, defaultCost } = model;
	const idxA = new Int32Array(lenA);
	const idxB = new Int32Array(lenB);
	const gapA = new Float64Array(lenA);
	const gapB = new Float64Array(lenB);

	for (let i = 0; i < lenA; i++) {
		const ix = charToIdx.get(ca[i]!) ?? -1;
		idxA[i] = ix;
		gapA[i] = ix >= 0 ? costs[ix]![gapIdx]! : defaultCost;
	}
	for (let j = 0; j < lenB; j++) {
		const ix = charToIdx.get(cb[j]!) ?? -1;
		idxB[j] = ix;
		gapB[j] = ix >= 0 ? costs[ix]![gapIdx]! : defaultCost;
	}

	if (lenA === 0) {
		let sum = 0;
		for (let j = 0; j < lenB; j++) sum += gapB[j]!;
		return sum;
	}
	if (lenB === 0) {
		let sum = 0;
		for (let i = 0; i < lenA; i++) sum += gapA[i]!;
		return sum;
	}

	let prev = new Float64Array(lenB + 1);
	let curr = new Float64Array(lenB + 1);
	for (let j = 1; j <= lenB; j++) {
		prev[j] = prev[j - 1]! + gapB[j - 1]!;
	}

	for (let i = 1; i <= lenA; i++) {
		const ia = idxA[i - 1]!;
		const chA = ca[i - 1]!;
		const ga = gapA[i - 1]!;
		const rowA = ia >= 0 ? costs[ia]! : null;
		curr[0] = prev[0]! + ga;
		for (let j = 1; j <= lenB; j++) {
			let sub: number;
			if (chA === cb[j - 1]!) {
				sub = 0;
			} else if (rowA !== null && idxB[j - 1]! >= 0) {
				sub = rowA[idxB[j - 1]!]!;
			} else {
				sub = defaultCost;
			}
			const delC = prev[j]! + ga;
			const insC = curr[j - 1]! + gapB[j - 1]!;
			const subC = prev[j - 1]! + sub;
			curr[j] = delC <= insC ? (delC <= subC ? delC : subC) : insC <= subC ? insC : subC;
		}
		const tmp = prev;
		prev = curr;
		curr = tmp;
	}

	return prev[lenB]!;
}

export function pmiNormalizedSimilarity(a: string, b: string, model: CompiledPmiModel): number {
	const maxLen = Math.max(Array.from(a).length, Array.from(b).length);
	if (maxLen === 0) return 0;
	const sim = 1 - pmiDistance(a, b, model) / maxLen;
	return sim < 0 ? 0 : sim > 1 ? 1 : sim;
}

export function fnv1a32(text: string): number {
	const bytes = utf8Encoder.encode(text);
	let h = 0x811c9dc5;
	for (const byte of bytes) {
		h = Math.imul(h ^ byte, 0x01000193) >>> 0;
	}
	return h;
}

// Function to normalize the word and replace ß with ss
export function canonicalKey(raw: string | null | undefined): string {
	return normalizeDialect(raw).replaceAll("ß", "ss");
}

export function normalizeDialect(raw: string | null | undefined): string {
	if (!raw) return "";
	return raw
		.normalize("NFC")
		.replaceAll("\u00a0", " ")
		.replaceAll("ẞ", "ß")
		.toLowerCase()
		.replace(OUTER_PUNCT_RE, "")
		.replace(MULTI_SPACE_RE, " ")
		.trim();
}

export function koelnerPhonetik(text: string): string {
	if (!text) return "";
	const s = text
		.normalize("NFC")
		.replaceAll("ẞ", "ß")
		.toLowerCase()
		.replaceAll("ä", "a")
		.replaceAll("ö", "o")
		.replaceAll("ü", "u")
		.replaceAll("ß", "ss")
		.replace(NON_ASCII_LETTERS_RE, "");

	if (!s) return "";

	const codes: string[] = [];
	for (let i = 0; i < s.length; i++) {
		const ch = s[i]!;
		const prevCh = i > 0 ? s[i - 1]! : "";
		const nextCh = i + 1 < s.length ? s[i + 1]! : "";

		if (VOWELS.has(ch)) {
			codes.push("0");
		} else if (ch === "h") {
			continue;
		} else if (ch === "b") {
			codes.push("1");
		} else if (ch === "p") {
			codes.push(nextCh === "h" ? "3" : "1");
		} else if (DT_SET.has(ch)) {
			codes.push(CSZ_SET.has(nextCh) ? "8" : "2");
		} else if (FVW_SET.has(ch)) {
			codes.push("3");
		} else if (GKQ_SET.has(ch)) {
			codes.push("4");
		} else if (ch === "c") {
			if (i === 0) {
				codes.push(C_INIT_4.has(nextCh) ? "4" : "8");
			} else if (SZ_SET.has(prevCh)) {
				codes.push("8");
			} else {
				codes.push(C_MID_4.has(nextCh) ? "4" : "8");
			}
		} else if (ch === "x") {
			if (CKQ_SET.has(prevCh)) {
				codes.push("8");
			} else {
				codes.push("4", "8");
			}
		} else if (ch === "l") {
			codes.push("5");
		} else if (MN_SET.has(ch)) {
			codes.push("6");
		} else if (ch === "r") {
			codes.push("7");
		} else if (SZ_SET.has(ch)) {
			codes.push("8");
		}
	}

	if (codes.length === 0) return "";

	const deduped: string[] = [codes[0]!];
	for (let i = 1; i < codes.length; i++) {
		const d = codes[i]!;
		if (d !== deduped[deduped.length - 1]) {
			deduped.push(d);
		}
	}

	let out = deduped[0]!;
	for (let i = 1; i < deduped.length; i++) {
		if (deduped[i] !== "0") {
			out += deduped[i]!;
		}
	}
	return out;
}

export function normalizedLevenshtein(a: string, b: string): number {
	const ca = Array.from(a);
	const cb = Array.from(b);
	const lenA = ca.length;
	const lenB = cb.length;
	const maxLen = Math.max(lenA, lenB);
	if (maxLen === 0) return 0;
	if (lenA === 0 || lenB === 0) return 0;

	let prev = new Int32Array(lenB + 1);
	let curr = new Int32Array(lenB + 1);
	for (let j = 0; j <= lenB; j++) {
		prev[j] = j;
	}

	for (let i = 1; i <= lenA; i++) {
		curr[0] = i;
		const charA = ca[i - 1]!;
		for (let j = 1; j <= lenB; j++) {
			const cost = charA === cb[j - 1]! ? 0 : 1;
			const del = prev[j]! + 1;
			const ins = curr[j - 1]! + 1;
			const sub = prev[j - 1]! + cost;
			curr[j] = del < ins ? (del < sub ? del : sub) : ins < sub ? ins : sub;
		}
		const tmp = prev;
		prev = curr;
		curr = tmp;
	}

	return 1 - prev[lenB]! / maxLen;
}

export function blendedSimilarity(
	a: string,
	b: string,
	simConfig: SimilarityConfig = DEFAULT_SIMILARITY_CONFIG,
): number {
	const strSim = normalizedLevenshtein(a, b);
	const { lev: wLev, phon: wPhon, pmi: rawWPmi } = simConfig.weights;
	const wPmi = rawWPmi > 0 && simConfig.pmiModel !== null ? rawWPmi : 0;
	const pmiSim =
		wPmi > 0 && simConfig.pmiModel !== null ? pmiNormalizedSimilarity(a, b, simConfig.pmiModel) : 0;

	if (wPhon > 0) {
		const pa = koelnerPhonetik(a);
		const pb = koelnerPhonetik(b);
		if (!pa || !pb) {
			return (wLev + wPhon) * strSim + wPmi * pmiSim;
		}
		return wLev * strSim + wPhon * normalizedLevenshtein(pa, pb) + wPmi * pmiSim;
	}
	return wLev * strSim + wPmi * pmiSim;
}

export function splitNormalizedSegments(raw: string | null | undefined): string[] {
	if (!raw) return [];
	const parts = raw.split(MULTI_ANSWER_SPLIT_RE);
	const seen = new Set<string>();
	const segments: string[] = [];
	for (const part of parts) {
		const norm = normalizeDialect(part);
		if (norm && !seen.has(norm)) {
			seen.add(norm);
			segments.push(norm);
		}
	}
	return segments;
}

export function matchQuestion(
	matcher: MatcherData,
	rawInput: string | null | undefined,
	simConfig: SimilarityConfig = DEFAULT_SIMILARITY_CONFIG,
): MatchResult {
	const fullNorm = normalizeDialect(rawInput);
	if (!fullNorm) {
		return { outcome: matcher.unrecIndex, usedExact: false };
	}

	if (Object.hasOwn(matcher.exactLookup, fullNorm)) {
		const hit = matcher.exactLookup[fullNorm]!;
		if (hit >= 0) {
			return { outcome: hit, usedExact: true };
		}
		return { outcome: matcher.ambigIndex, usedExact: true };
	}

	const segments = splitNormalizedSegments(rawInput);
	if (segments.length === 0) {
		return { outcome: matcher.unrecIndex, usedExact: false };
	}
	if (segments.length > MAX_MULTI_SEGMENTS) {
		return { outcome: matcher.ambigIndex, usedExact: false };
	}

	const scores = new Float64Array(matcher.V);
	let ambigExactHit = false;
	const { lev: wLev, phon: wPhon, pmi: rawWPmi } = simConfig.weights;
	const wPmi = rawWPmi > 0 && simConfig.pmiModel !== null ? rawWPmi : 0;

	for (const seg of segments) {
		if (Object.hasOwn(matcher.exactLookup, seg)) {
			const hit = matcher.exactLookup[seg]!;
			if (hit >= 0) {
				if (1 > scores[hit]!) {
					scores[hit] = 1;
				}
			} else {
				ambigExactHit = true;
			}
		} else {
			const segPhon = wPhon > 0 ? koelnerPhonetik(seg) : "";
			for (const entry of matcher.fuzzySpellings) {
				const strSim = normalizedLevenshtein(seg, entry.s);
				if (strSim < STR_SIM_CUTOFF) continue;

				const pmiSim =
					wPmi > 0 && simConfig.pmiModel !== null
						? pmiNormalizedSimilarity(seg, entry.s, simConfig.pmiModel)
						: 0;

				let blended: number;
				if (wPhon > 0) {
					if (!segPhon || !entry.p) {
						blended = (wLev + wPhon) * strSim + wPmi * pmiSim;
					} else {
						blended =
							wLev * strSim + wPhon * normalizedLevenshtein(segPhon, entry.p) + wPmi * pmiSim;
					}
				} else {
					blended = wLev * strSim + wPmi * pmiSim;
				}

				if (blended > scores[entry.v]!) {
					scores[entry.v] = blended;
				}
			}
		}
	}

	if (ambigExactHit) {
		return { outcome: matcher.ambigIndex, usedExact: false };
	}

	if (matcher.V === 0) {
		return { outcome: matcher.unrecIndex, usedExact: false };
	}

	let bestIdx = 0;
	let s1 = -1;
	let s2 = -1;
	for (let v = 0; v < matcher.V; v++) {
		const sc = scores[v]!;
		if (sc > s1) {
			s2 = s1;
			s1 = sc;
			bestIdx = v;
		} else if (sc > s2) {
			s2 = sc;
		}
	}

	if (s1 < MIN_MATCH_SCORE) {
		return { outcome: matcher.unrecIndex, usedExact: false };
	}
	if (matcher.V >= 2 && s1 - s2 < AMBIG_MARGIN) {
		return { outcome: matcher.ambigIndex, usedExact: false };
	}

	return { outcome: bestIdx, usedExact: false };
}
