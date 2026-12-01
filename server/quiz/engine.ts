/**
 * Pure TypeScript Bayesian adaptive dialect quiz engine.
 *
 * Mirrors `quiz-pipeline/src/dialect_quiz/engine.py` bit-for-bit:
 *
 * - Tempered neutral-NA Bayesian posterior update (1/T)
 * - O(N + V*K) Expected Information Gain selector
 * - Region-guarded stopping rules with global insufficient_signal override
 * - Deterministic FNV-1a tie-breaking
 */

import {
	blendedSimilarity,
	DEFAULT_SIMILARITY_CONFIG,
	fnv1a32,
	matchQuestion,
	type MatcherData,
	NA_CODE,
	type SimilarityConfig,
	canonicalKey,
} from "./matcher.ts";

export const MAX_STEPS = 10;
export const MIN_EARLY_STOP_STEPS = 6;
export const MIN_EARLY_STOP_RECOGNIZED = 3;
export const LOW_MARGINAL_IG_BITS = 0.02;
export const LOW_MARGINAL_REG_IG_BITS = 0.01;
export const TWIN_CONVERGED_TOP_PROB = 0.65;
export const TWIN_CONVERGED_RATIO = 2.5;
export const TWIN_CONVERGED_MAX_REG_ENTROPY = 0.65;
export const REGION_CONVERGED_MIN_STEPS = 7;
export const REGION_CONVERGED_MAX_ENTROPY = 0.35;
export const REGION_CONVERGED_MAX_IG = 0.2;
export const REGION_CONVERGED_MAX_REG_IG = 0.05;
export const INSUFFICIENT_ENTROPY_REDUCTION = 0.01;
export const MATCH_SCORE_SIM_FLOOR = 0.5;
export const KNOWN_REGION_COUNT = 9;
export const PROB_TOL = 1e-12;
export const XLOG2_EPS = 1e-15;

export interface RegionalModelParams {
	alpha: number;
	temperature: number;
	regWeight: number;
	hierBeta: number;
	priorMode: "pop" | "emp";
}

export interface StoppingParams {
	maxSteps: number;
	minEarlyStopSteps: number;
	minEarlyStopRecognized: number;
	lowMarginalIgBits: number;
	lowMarginalRegIgBits?: number;
	twinConvergedTopProb: number;
	twinConvergedRatio: number;
	twinConvergedMaxRegEntropy: number;
	regionConvergedMinSteps: number;
	regionConvergedMaxEntropy: number;
	regionConvergedMaxIg: number;
	regionConvergedMaxRegIg?: number;
}

export const DEFAULT_STOPPING_PARAMS: StoppingParams = {
	maxSteps: MAX_STEPS,
	minEarlyStopSteps: MIN_EARLY_STOP_STEPS,
	minEarlyStopRecognized: MIN_EARLY_STOP_RECOGNIZED,
	lowMarginalIgBits: LOW_MARGINAL_IG_BITS,
	lowMarginalRegIgBits: LOW_MARGINAL_REG_IG_BITS,
	twinConvergedTopProb: TWIN_CONVERGED_TOP_PROB,
	twinConvergedRatio: TWIN_CONVERGED_RATIO,
	twinConvergedMaxRegEntropy: TWIN_CONVERGED_MAX_REG_ENTROPY,
	regionConvergedMinSteps: REGION_CONVERGED_MIN_STEPS,
	regionConvergedMaxEntropy: REGION_CONVERGED_MAX_ENTROPY,
	regionConvergedMaxIg: REGION_CONVERGED_MAX_IG,
	regionConvergedMaxRegIg: REGION_CONVERGED_MAX_REG_IG,
};

export interface SignatureWord {
	questionId: string;
	variable: string;
	word: string;
	lift: number;
	regionalCount: number;
}

export interface BundleQuestion extends MatcherData {
	id: string;
	frNum: string;
	variable: string;
	text: string;
	rawText: string;
	image: string;
	isSentencePrompt: boolean;
	selectedTau?: number;
	variants: string[];
	C: number[][];
	/** Optional RegNB P(v | r) table of shape (R x V) aligned with participantsFile.knownRegions */
	regionalProbs?: number[][];
	diagnostics: {
		u_q: number;
		m_q: number;
		nValid: number;
		clusterEntropyBits: number;
		raoQuadraticEntropy: number;
		lcDiversityQ1: number;
	};
}

export type TwinGender = "weiblich" | "männlich" | "divers";

export interface BundleParticipant {
	anonCode: string;
	bundesland: string;
	ort: string | null;
	plz?: string | null;
	lat?: number | null;
	lon?: number | null;
	dialectName: string | null;
	birthDecade: string | null;
	gender?: TwinGender | null;
	isStudent?: boolean | null;
	jobDescription?: string | null;
	answeredCount: number;
	signatureWords: SignatureWord[];
}

export interface BundleParticipantsFile {
	form: "FB1" | "FB2";
	count: number;
	nQuestions: number;
	regionPriors: Record<string, number>;
	knownRegions?: string[];
	regionalModelPrior?: number[];
	empKnownRegionPriors?: Record<string, number>;
	participants: BundleParticipant[];
}

export interface LoadedFormBundle {
	form: "FB1" | "FB2";
	questions: BundleQuestion[];
	questionIndexById: Map<string, number>;
	participants: BundleParticipant[];
	regionPriors: Record<string, number>;
	/** Ordered Austrian Bundesländer aligned with BundleQuestion.regionalProbs rows */
	knownRegions?: string[];
	/** Ordered prior vector aligned with knownRegions */
	regionalModelPrior?: Float64Array;
	/** Empirical survey shares of known regions (for de-biased hierarchical twin lift) */
	empKnownRegionPriors?: Record<string, number>;
	/** Regional Dirichlet-Multinomial & Hybrid EIG parameters */
	regionalModel?: RegionalModelParams;
	/** Row-major uint8 matrix: answers[i * nQuestions + q], 255 = NA */
	answers: Uint8Array;
	/** Precomputed H(C_q[v, :]) in bits for each question q and variant v */
	rowEntropies: Float64Array[];
	/** Posterior tempering parameter T >= 1.0 */
	temperature: number;
	/** Learned similarity weights & optional Wieling (2012) PMI alignment cost matrix */
	similarityConfig: SimilarityConfig;
	/** Stopping rule parameters from manifest */
	stoppingParams: StoppingParams;
}

export interface HistoryItem {
	questionId: string;
	rawText?: string;
	cleanedText?: string;
	skip?: boolean;
}

export interface StopDecision {
	shouldStop: boolean;
	stopReason: StopReason | null;
	insufficientData: boolean;
	entropyReduction: number;
	regionalEntropy: number;
}

export type StopReason =
	| "max_steps"
	| "no_more_questions"
	| "low_marginal_ig"
	| "twin_converged"
	| "region_converged"
	| "insufficient_signal";

export interface ReplayedAnswerSummary {
	questionId: string;
	variable: string;
	image: string;
	rawText: string;
	cleanedText: string;
	skipped: boolean;
	outcomeType: "recognized" | "ambig" | "unrec" | "skipped";
	matchedVariant: string | null;
	outcomeCode: number | null;
}

export interface RankedTwin {
	participantIdx: number;
	anonCode: string;
	probability: number;
	matchScore: number;
	tieGroupSize: number;
	bundesland: string;
	ort: string | null;
	plz: string | null;
	lat: number | null;
	lon: number | null;
	dialectName: string | null;
	birthDecade: string | null;
	gender: TwinGender | null;
	isStudent: boolean | null;
	jobDescription: string | null;
	answeredCount: number;
	signatureWords: SignatureWord[];
	sharedAnswersCount: number;
	comparableAnswersCount: number;
}

export interface ReplayResult {
	posterior: Float64Array;
	steps: number;
	recognizedCount: number;
	answersSig: string;
	historySummary: ReplayedAnswerSummary[];
	nextQuestionIdx: number | null;
	nextQuestionIg: number;
	stopDecision: StopDecision;
	regionalDistribution: Record<string, number>;
	regionalLift: Record<string, number>;
	regionalConfidence: number;
	topTwins: RankedTwin[];
}

export function xlog2(x: number): number {
	return x > XLOG2_EPS ? x * Math.log2(x) : 0;
}

export function precomputeRowEntropies(C: number[][]): Float64Array {
	const V = C.length;
	const ent = new Float64Array(V);
	for (let v = 0; v < V; v++) {
		const row = C[v]!;
		let s = 0;
		for (let y = 0; y < row.length; y++) {
			s -= xlog2(row[y]!);
		}
		ent[v] = s;
	}
	return ent;
}

export function entropyBits(probs: ArrayLike<number>): number {
	let total = 0;
	for (let i = 0; i < probs.length; i++) {
		total -= xlog2(probs[i]!);
	}
	return total;
}

export function updatePosterior(
	p: Float64Array,
	answers: Uint8Array,
	nQuestions: number,
	qIdx: number,
	C: number[][],
	y: number,
	temperature = 1.0,
): { posterior: Float64Array; wasRecognized: boolean } {
	const V = C.length;
	if (y < 0 || y >= V) {
		return { posterior: p.slice(), wasRecognized: false };
	}

	const n = p.length;
	let wAns = 0;
	for (let i = 0; i < n; i++) {
		if (answers[i * nQuestions + qIdx] !== NA_CODE) {
			wAns += p[i]!;
		}
	}
	if (wAns <= PROB_TOL) {
		return { posterior: p.slice(), wasRecognized: false };
	}

	const weighted = new Float64Array(n);
	let lAnsSum = 0;
	const invTemp = temperature !== 1.0 ? 1.0 / temperature : 1.0;

	for (let i = 0; i < n; i++) {
		const v = answers[i * nQuestions + qIdx]!;
		if (v !== NA_CODE) {
			const rawLik = C[v]![y]!;
			const lik = invTemp !== 1.0 ? Math.pow(rawLik, invTemp) : rawLik;
			const wl = p[i]! * lik;
			weighted[i] = wl;
			lAnsSum += wl;
		}
	}

	const lAnsBar = lAnsSum / wAns;
	if (lAnsBar <= PROB_TOL || lAnsSum <= PROB_TOL) {
		return { posterior: p.slice(), wasRecognized: false };
	}

	const pNext = p.slice();
	const scale = wAns / lAnsSum;
	let total = 0;
	for (let i = 0; i < n; i++) {
		if (answers[i * nQuestions + qIdx] !== NA_CODE) {
			pNext[i] = weighted[i]! * scale;
		}
		total += pNext[i]!;
	}

	if (Math.abs(total - 1) > 1e-14) {
		for (let i = 0; i < n; i++) {
			pNext[i] = pNext[i]! / total;
		}
	}

	return { posterior: pNext, wasRecognized: true };
}

export function expectedIG(
	p: Float64Array,
	answers: Uint8Array,
	nQuestions: number,
	qIdx: number,
	C: number[][],
	rowEntropies: Float64Array,
): number {
	const V = C.length;
	if (V <= 1) return 0;

	const K = C[0]!.length;
	const W = new Float64Array(V);
	let wAns = 0;
	const n = p.length;

	for (let i = 0; i < n; i++) {
		const v = answers[i * nQuestions + qIdx]!;
		if (v !== NA_CODE) {
			const pi = p[i]!;
			W[v] = W[v]! + pi;
			wAns += pi;
		}
	}

	if (wAns <= PROB_TOL) return 0;

	const qBar = new Float64Array(K);
	let hCond = 0;
	for (let v = 0; v < V; v++) {
		const piV = W[v]! / wAns;
		if (piV === 0) continue;
		hCond += piV * rowEntropies[v]!;
		const row = C[v]!;
		for (let y = 0; y < K; y++) {
			qBar[y] = qBar[y]! + piV * row[y]!;
		}
	}

	let hQ = 0;
	for (let y = 0; y < K; y++) {
		hQ -= xlog2(qBar[y]!);
	}

	const ig = wAns * (hQ - hCond);
	return ig > 0 ? ig : 0;
}

export function computeRegionalDistribution(
	p: Float64Array,
	participants: BundleParticipant[],
): Record<string, number> {
	const sums = new Map<string, number>();
	for (let i = 0; i < p.length; i++) {
		const region = participants[i]!.bundesland;
		sums.set(region, (sums.get(region) ?? 0) + p[i]!);
	}
	const out: Record<string, number> = {};
	for (const region of Array.from(sums.keys()).sort()) {
		out[region] = sums.get(region)!;
	}
	return out;
}

export function computeRegionalLift(
	posteriorDist: Record<string, number>,
	priorDist: Record<string, number>,
): Record<string, number> {
	const out: Record<string, number> = {};
	for (const [region, prior] of Object.entries(priorDist)) {
		if (prior > PROB_TOL) {
			out[region] = (posteriorDist[region] ?? 0) / prior;
		}
	}
	return out;
}

export function regionalProbsToRecord(
	pReg: Float64Array,
	knownRegions: string[],
): Record<string, number> {
	const out: Record<string, number> = {};
	for (let r = 0; r < knownRegions.length; r++) {
		out[knownRegions[r]!] = pReg[r]!;
	}
	return out;
}

export function computeRegionalConfidence(
	probs: ArrayLike<number>,
	nKnownRegions = KNOWN_REGION_COUNT,
): number {
	const rCount = Math.max(nKnownRegions, probs.length);
	if (rCount <= 1) return 0;
	const maxEnt = Math.log2(rCount);
	return Math.max(0, Math.min(1, 1 - entropyBits(probs) / maxEnt));
}

export function computeEmpKnownRegionPriors(
	participants: BundleParticipant[],
	knownRegions: string[],
): Record<string, number> {
	const knownSet = new Set(knownRegions);
	const counts = new Map<string, number>();
	for (const r of knownRegions) counts.set(r, 0);
	let total = 0;
	for (const p of participants) {
		if (knownSet.has(p.bundesland)) {
			counts.set(p.bundesland, (counts.get(p.bundesland) ?? 0) + 1);
			total++;
		}
	}
	const out: Record<string, number> = {};
	const denom = total > 0 ? total : knownRegions.length;
	for (const r of knownRegions) {
		out[r] = total > 0 ? (counts.get(r) ?? 0) / denom : 1 / denom;
	}
	return out;
}

export function buildTwinPrior(
	participants: BundleParticipant[],
	knownRegions: string[] | undefined,
	regionalPrior: Float64Array | undefined,
	empKnownPriors: Record<string, number> | undefined,
): Float64Array {
	const n = participants.length;
	const p = new Float64Array(n);
	if (n === 0) return p;
	if (!knownRegions || !regionalPrior || regionalPrior.length !== knownRegions.length) {
		p.fill(1 / n);
		return p;
	}

	const emp = empKnownPriors ?? computeEmpKnownRegionPriors(participants, knownRegions);
	const weightByRegion = new Map<string, number>();
	for (let r = 0; r < knownRegions.length; r++) {
		const name = knownRegions[r]!;
		const empP = emp[name] ?? 0;
		weightByRegion.set(name, empP > PROB_TOL ? Math.max(regionalPrior[r]! / empP, 1e-6) : 1.0);
	}

	let total = 0;
	for (let i = 0; i < n; i++) {
		const w = weightByRegion.get(participants[i]!.bundesland) ?? 1.0;
		p[i] = w;
		total += w;
	}
	if (total <= PROB_TOL) {
		p.fill(1 / n);
		return p;
	}
	for (let i = 0; i < n; i++) {
		p[i] = p[i]! / total;
	}
	return p;
}

export function updateRegionalPosterior(
	pReg: Float64Array,
	regionalProbs: number[][],
	C: number[][],
	y: number,
	regTemperature = 1.0,
): Float64Array {
	const V = C.length;
	if (y < 0 || y >= V) {
		return pReg.slice();
	}
	const R = pReg.length;
	const unnorm = new Float64Array(R);
	const invTemp = regTemperature !== 1.0 ? 1.0 / regTemperature : 1.0;
	let total = 0;

	for (let r = 0; r < R; r++) {
		const pRow = regionalProbs[r]!;
		let lik = 0;
		for (let v = 0; v < V; v++) {
			lik += pRow[v]! * C[v]![y]!;
		}
		if (lik < PROB_TOL) lik = PROB_TOL;
		const effLik = invTemp !== 1.0 ? Math.pow(lik, invTemp) : lik;
		const val = pReg[r]! * effLik;
		unnorm[r] = val;
		total += val;
	}

	if (total <= PROB_TOL) {
		return pReg.slice();
	}
	for (let r = 0; r < R; r++) {
		unnorm[r] = unnorm[r]! / total;
	}
	return unnorm;
}

export function expectedRegionalIG(
	pReg: Float64Array,
	regionalProbs: number[][],
	C: number[][],
): number {
	const V = C.length;
	if (V <= 1) return 0;
	const K = C[0]!.length;
	const R = pReg.length;

	const pY = new Float64Array(K);
	let hCond = 0;
	const rowY = new Float64Array(K);

	for (let r = 0; r < R; r++) {
		const pr = pReg[r]!;
		const pRow = regionalProbs[r]!;
		rowY.fill(0);
		for (let v = 0; v < V; v++) {
			const pv = pRow[v]!;
			if (pv === 0) continue;
			const cRow = C[v]!;
			for (let y = 0; y < K; y++) {
				rowY[y] = rowY[y]! + pv * cRow[y]!;
			}
		}
		let hRow = 0;
		for (let y = 0; y < K; y++) {
			const py = rowY[y]!;
			pY[y] = pY[y]! + pr * py;
			hRow -= xlog2(py);
		}
		hCond += pr * hRow;
	}

	let hY = 0;
	for (let y = 0; y < K; y++) {
		hY -= xlog2(pY[y]!);
	}
	const ig = hY - hCond;
	return ig > 0 ? ig : 0;
}

export function computeHierarchicalTwinPosterior(
	pTwin: Float64Array,
	pReg: Float64Array | null,
	participants: BundleParticipant[],
	knownRegions: string[] | undefined,
	regionalPrior: Float64Array | undefined,
	hierBeta: number,
): Float64Array {
	if (
		!pReg ||
		!knownRegions ||
		!regionalPrior ||
		regionalPrior.length !== knownRegions.length ||
		hierBeta <= 0
	) {
		return pTwin.slice();
	}
	const multByRegion = new Map<string, number>();
	for (let r = 0; r < knownRegions.length; r++) {
		const name = knownRegions[r]!;
		const baseP = Math.max(regionalPrior[r]!, 1e-6);
		const lift = Math.max(pReg[r]! / baseP, 1e-6);
		multByRegion.set(name, Math.pow(lift, hierBeta));
	}

	const n = pTwin.length;
	const lifted = new Float64Array(n);
	let total = 0;
	for (let i = 0; i < n; i++) {
		const mult = multByRegion.get(participants[i]!.bundesland) ?? 1.0;
		const val = pTwin[i]! * mult;
		lifted[i] = val;
		total += val;
	}
	if (total <= PROB_TOL) {
		return pTwin.slice();
	}
	for (let i = 0; i < n; i++) {
		lifted[i] = lifted[i]! / total;
	}
	return lifted;
}

export function countTieGroup(p: Float64Array, idx: number, tol = PROB_TOL): number {
	if (idx < 0 || idx >= p.length) return 0;
	const target = p[idx]!;
	let count = 0;
	for (let i = 0; i < p.length; i++) {
		if (Math.abs(p[i]! - target) <= tol) {
			count++;
		}
	}
	return count;
}

export function computeLexicalMatchScore(
	userOutcomes: Array<{ qIdx: number; outcomeCode: number }>,
	answers: Uint8Array,
	nQuestions: number,
	participantIdx: number,
	questions: BundleQuestion[],
	simConfig: SimilarityConfig,
	simFloor = MATCH_SCORE_SIM_FLOOR,
): number {
	let comparable = 0;
	let creditSum = 0;
	const denom = Math.max(1 - simFloor, 1e-6);
	for (const item of userOutcomes) {
		const twinVal = answers[participantIdx * nQuestions + item.qIdx]!;
		if (twinVal === NA_CODE) continue;
		comparable++;
		if (twinVal === item.outcomeCode) {
			creditSum += 1;
		} else {
			const qVars = questions[item.qIdx]!.variants;
			const userLabel = qVars[item.outcomeCode];
			const twinLabel = qVars[twinVal];
			if (userLabel && twinLabel) {
				const sim = blendedSimilarity(
					// use canonicalKey instead and process the ß to ss
					canonicalKey(userLabel),
					canonicalKey(twinLabel),
					simConfig,
				);
				if (sim > simFloor) {
					creditSum += (sim - simFloor) / denom;
				}
			}
		}
	}
	return comparable > 0 ? creditSum / comparable : 0;
}

export function rankLiveTopTwins(
	p: Float64Array,
	participants: BundleParticipant[],
	answersSig: string,
	topK = 3,
	tol = PROB_TOL,
): number[] {
	const n = p.length;
	if (n === 0) return [];

	const order = Array.from({ length: n }, (_, i) => i).sort((a, b) => p[b]! - p[a]!);
	const ranked: number[] = [];
	let idx = 0;

	while (idx < n && ranked.length < topK) {
		const anchorP = p[order[idx]!]!;
		const group: number[] = [order[idx]!];
		idx++;
		while (idx < n && anchorP - p[order[idx]!]! <= tol) {
			group.push(order[idx]!);
			idx++;
		}
		group.sort((a, b) => {
			const pa = participants[a]!;
			const pb = participants[b]!;
			if (pb.answeredCount !== pa.answeredCount) {
				return pb.answeredCount - pa.answeredCount;
			}
			const ha = fnv1a32(`${answersSig}|${pa.anonCode}`);
			const hb = fnv1a32(`${answersSig}|${pb.anonCode}`);
			if (ha !== hb) {
				return ha - hb;
			}
			return pa.anonCode < pb.anonCode ? -1 : pa.anonCode > pb.anonCode ? 1 : 0;
		});
		ranked.push(...group);
	}

	return ranked.slice(0, topK);
}

export function evaluateStopping(
	p: Float64Array,
	steps: number,
	recognizedCount: number,
	hasUnasked: boolean,
	maxIg: number,
	regionalDist: Record<string, number>,
	params: StoppingParams = DEFAULT_STOPPING_PARAMS,
	maxRegIg?: number,
	priorEntropy?: number,
): StopDecision {
	const n = p.length;
	const baseEnt =
		priorEntropy !== undefined && priorEntropy > PROB_TOL ? priorEntropy : n > 1 ? Math.log2(n) : 1;
	const hT = entropyBits(p);
	const entropyReduction = baseEnt > 0 ? Math.max(0, 1 - hT / baseEnt) : 0;
	const regionalEntropy = entropyBits(Object.values(regionalDist));

	let topProb = 0;
	let runnerUp = 0;
	for (let i = 0; i < n; i++) {
		const val = p[i]!;
		if (val > topProb) {
			runnerUp = topProb;
			topProb = val;
		} else if (val > runnerUp) {
			runnerUp = val;
		}
	}

	const lowRegIgBits = params.lowMarginalRegIgBits ?? LOW_MARGINAL_REG_IG_BITS;
	const regConvMaxRegIg = params.regionConvergedMaxRegIg ?? REGION_CONVERGED_MAX_REG_IG;
	const regIgLow = maxRegIg === undefined ? true : maxRegIg < lowRegIgBits;
	const regConvIgOk =
		maxRegIg !== undefined ? maxRegIg < regConvMaxRegIg : maxIg < params.regionConvergedMaxIg;

	let reason: StopReason | null = null;
	if (steps >= params.maxSteps) {
		reason = "max_steps";
	} else if (!hasUnasked) {
		reason = "no_more_questions";
	} else if (
		steps >= params.minEarlyStopSteps &&
		recognizedCount >= params.minEarlyStopRecognized
	) {
		if (maxIg < params.lowMarginalIgBits && regIgLow) {
			reason = "low_marginal_ig";
		} else if (
			topProb >= params.twinConvergedTopProb &&
			topProb >= params.twinConvergedRatio * runnerUp &&
			regionalEntropy <= params.twinConvergedMaxRegEntropy
		) {
			reason = "twin_converged";
		} else if (
			steps >= params.regionConvergedMinSteps &&
			regionalEntropy <= params.regionConvergedMaxEntropy &&
			regConvIgOk
		) {
			reason = "region_converged";
		}
	}

	if (reason === null) {
		return {
			shouldStop: false,
			stopReason: null,
			insufficientData: false,
			entropyReduction,
			regionalEntropy,
		};
	}

	if (recognizedCount === 0 || entropyReduction < INSUFFICIENT_ENTROPY_REDUCTION) {
		return {
			shouldStop: true,
			stopReason: "insufficient_signal",
			insufficientData: true,
			entropyReduction,
			regionalEntropy,
		};
	}

	return {
		shouldStop: true,
		stopReason: reason,
		insufficientData: false,
		entropyReduction,
		regionalEntropy,
	};
}

export function replaySession(
	bundle: LoadedFormBundle,
	history: HistoryItem[],
	overrideStoppingParams?: StoppingParams,
): ReplayResult {
	const n = bundle.participants.length;
	const nQuestions = bundle.questions.length;

	const simConfig = bundle.similarityConfig ?? DEFAULT_SIMILARITY_CONFIG;
	const temperature = bundle.temperature ?? 1.0;
	const stoppingParams = overrideStoppingParams ?? bundle.stoppingParams ?? DEFAULT_STOPPING_PARAMS;

	const regModel = bundle.regionalModel;
	const knownRegions = bundle.knownRegions;
	const hasRegNb = Boolean(
		regModel &&
		knownRegions &&
		knownRegions.length > 0 &&
		bundle.regionalModelPrior &&
		bundle.regionalModelPrior.length === knownRegions.length &&
		bundle.questions.every((q) => Array.isArray(q.regionalProbs)),
	);

	let p: Float64Array = hasRegNb
		? buildTwinPrior(
				bundle.participants,
				knownRegions,
				bundle.regionalModelPrior,
				bundle.empKnownRegionPriors,
			)
		: new Float64Array(n).fill(n > 0 ? 1 / n : 0);
	const priorEntropy = entropyBits(p);

	let pReg: Float64Array | null =
		hasRegNb && bundle.regionalModelPrior ? bundle.regionalModelPrior.slice() : null;
	const regTemp = regModel?.temperature ?? 1.0;
	const regWeight = hasRegNb ? (regModel?.regWeight ?? 0) : 0;
	const hierBeta = hasRegNb ? (regModel?.hierBeta ?? 0) : 0;

	const asked = new Set<number>();
	const sigParts: string[] = [];
	const historySummary: ReplayedAnswerSummary[] = [];
	const recognizedOutcomes: Array<{ qIdx: number; outcomeCode: number }> = [];
	let steps = 0;
	let recognizedCount = 0;

	for (const entry of history) {
		const qIdx = bundle.questionIndexById.get(entry.questionId);
		if (qIdx === undefined || asked.has(qIdx)) continue;
		asked.add(qIdx);
		steps++;

		const q = bundle.questions[qIdx]!;
		const rawText = (entry.rawText ?? "").trim();
		const cleanedText = (entry.cleanedText ?? rawText).trim();

		if (entry.skip || !cleanedText) {
			sigParts.push(`${q.id}:skip`);
			historySummary.push({
				questionId: q.id,
				variable: q.variable,
				image: q.image,
				rawText,
				cleanedText,
				skipped: true,
				outcomeType: "skipped",
				matchedVariant: null,
				outcomeCode: null,
			});
			continue;
		}

		const match = matchQuestion(q, cleanedText, simConfig);
		sigParts.push(`${q.id}:${match.outcome}`);

		const updated = updatePosterior(
			p,
			bundle.answers,
			nQuestions,
			qIdx,
			q.C,
			match.outcome,
			temperature,
		);
		p = updated.posterior;
		if (updated.wasRecognized) {
			recognizedCount++;
			recognizedOutcomes.push({ qIdx, outcomeCode: match.outcome });
			if (pReg && q.regionalProbs) {
				pReg = updateRegionalPosterior(pReg, q.regionalProbs, q.C, match.outcome, regTemp);
			}
		}

		const outcomeType =
			match.outcome === q.ambigIndex
				? "ambig"
				: match.outcome === q.unrecIndex
					? "unrec"
					: "recognized";

		historySummary.push({
			questionId: q.id,
			variable: q.variable,
			image: q.image,
			rawText,
			cleanedText,
			skipped: false,
			outcomeType,
			matchedVariant: outcomeType === "recognized" ? (q.variants[match.outcome] ?? null) : null,
			outcomeCode: match.outcome,
		});
	}

	const unasked: number[] = [];
	for (let qIdx = 0; qIdx < nQuestions; qIdx++) {
		if (!asked.has(qIdx)) {
			unasked.push(qIdx);
		}
	}

	let bestQIdx: number | null = null;
	let selectedTwinIg = 0;
	let maxTwinIg = 0;
	let maxRegIg = 0;

	if (unasked.length > 0) {
		const twinIgs = new Float64Array(unasked.length);
		for (let k = 0; k < unasked.length; k++) {
			const qIdx = unasked[k]!;
			const q = bundle.questions[qIdx]!;
			const ig = expectedIG(p, bundle.answers, nQuestions, qIdx, q.C, bundle.rowEntropies[qIdx]!);
			twinIgs[k] = ig;
			if (ig > maxTwinIg) {
				maxTwinIg = ig;
			}
		}

		const regIgs = pReg ? new Float64Array(unasked.length) : null;
		if (pReg && regIgs) {
			for (let k = 0; k < unasked.length; k++) {
				const q = bundle.questions[unasked[k]!]!;
				const rig = expectedRegionalIG(pReg, q.regionalProbs!, q.C);
				regIgs[k] = rig;
				if (rig > maxRegIg) {
					maxRegIg = rig;
				}
			}
		}

		if (pReg && regIgs && regWeight > 0) {
			let bestPos = 0;
			let bestScore = -1;
			for (let k = 0; k < unasked.length; k++) {
				const tNorm = maxTwinIg > PROB_TOL ? twinIgs[k]! / maxTwinIg : 0;
				const rNorm = maxRegIg > PROB_TOL ? regIgs[k]! / maxRegIg : 0;
				const score = (1 - regWeight) * tNorm + regWeight * rNorm;
				if (score > bestScore) {
					bestScore = score;
					bestPos = k;
				}
			}
			bestQIdx = unasked[bestPos]!;
			selectedTwinIg = twinIgs[bestPos]!;
		} else {
			let bestPos = 0;
			let bestVal = twinIgs[0]!;
			for (let k = 1; k < unasked.length; k++) {
				if (twinIgs[k]! > bestVal) {
					bestVal = twinIgs[k]!;
					bestPos = k;
				}
			}
			bestQIdx = unasked[bestPos]!;
			selectedTwinIg = bestVal;
		}
	}

	const regionalDistribution =
		pReg && knownRegions
			? regionalProbsToRecord(pReg, knownRegions)
			: computeRegionalDistribution(p, bundle.participants);
	const regLiftPriors =
		pReg && knownRegions && bundle.regionalModelPrior
			? regionalProbsToRecord(bundle.regionalModelPrior, knownRegions)
			: bundle.regionPriors;
	const regionalLift = computeRegionalLift(regionalDistribution, regLiftPriors);

	let regionalConfidence: number;
	if (pReg) {
		regionalConfidence = computeRegionalConfidence(
			pReg,
			knownRegions?.length ?? KNOWN_REGION_COUNT,
		);
	} else {
		// Normalize fallback over known Bundesländer only (consistent 9-region scale)
		const knownProbs: number[] = [];
		let knownSum = 0;
		for (const [r, val] of Object.entries(regionalDistribution)) {
			if (r !== "Unbekannt") {
				knownProbs.push(val);
				knownSum += val;
			}
		}
		if (knownSum > PROB_TOL) {
			for (let i = 0; i < knownProbs.length; i++) {
				knownProbs[i] = knownProbs[i]! / knownSum;
			}
		}
		regionalConfidence = computeRegionalConfidence(knownProbs, KNOWN_REGION_COUNT);
	}

	const pRanked = computeHierarchicalTwinPosterior(
		p,
		pReg,
		bundle.participants,
		knownRegions,
		bundle.regionalModelPrior,
		hierBeta,
	);

	const stopDecision = evaluateStopping(
		pRanked,
		steps,
		recognizedCount,
		bestQIdx !== null,
		maxTwinIg,
		regionalDistribution,
		stoppingParams,
		pReg ? maxRegIg : undefined,
		priorEntropy,
	);

	const answersSig = sigParts.join("|");
	const topIndices = stopDecision.insufficientData
		? []
		: rankLiveTopTwins(pRanked, bundle.participants, answersSig, 3);

	const topTwins: RankedTwin[] = topIndices.map((idx) => {
		const part = bundle.participants[idx]!;
		let shared = 0;
		let comparable = 0;
		for (const item of recognizedOutcomes) {
			const twinVal = bundle.answers[idx * nQuestions + item.qIdx]!;
			if (twinVal !== NA_CODE) {
				comparable++;
				if (twinVal === item.outcomeCode) {
					shared++;
				}
			}
		}
		const matchScore = computeLexicalMatchScore(
			recognizedOutcomes,
			bundle.answers,
			nQuestions,
			idx,
			bundle.questions,
			simConfig,
		);
		const tieGroupSize = countTieGroup(pRanked, idx);
		const hasValidCoords =
			typeof part.lat === "number" &&
			typeof part.lon === "number" &&
			Number.isFinite(part.lat) &&
			Number.isFinite(part.lon) &&
			part.lat >= 46.0 &&
			part.lat <= 49.5 &&
			part.lon >= 9.0 &&
			part.lon <= 17.6;

		return {
			participantIdx: idx,
			anonCode: part.anonCode,
			probability: pRanked[idx]!,
			matchScore,
			tieGroupSize,
			bundesland: part.bundesland,
			ort: part.ort,
			plz: part.plz ?? null,
			lat: hasValidCoords ? part.lat! : null,
			lon: hasValidCoords ? part.lon! : null,
			dialectName: part.dialectName,
			birthDecade: part.birthDecade,
			gender: part.gender ?? null,
			isStudent: part.isStudent ?? null,
			jobDescription: part.jobDescription ?? null,
			answeredCount: part.answeredCount,
			signatureWords: part.signatureWords,
			sharedAnswersCount: shared,
			comparableAnswersCount: comparable,
		};
	});

	return {
		posterior: pRanked,
		steps,
		recognizedCount,
		answersSig,
		historySummary,
		nextQuestionIdx: stopDecision.shouldStop ? null : bestQIdx,
		nextQuestionIg: bestQIdx !== null ? selectedTwinIg : 0,
		stopDecision,
		regionalDistribution,
		regionalLift,
		regionalConfidence,
		topTwins,
	};
}
