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
	DEFAULT_SIMILARITY_CONFIG,
	fnv1a32,
	matchQuestion,
	type MatcherData,
	NA_CODE,
	type SimilarityConfig,
} from "./matcher.ts";

export const MAX_STEPS = 10;
export const MIN_EARLY_STOP_STEPS = 6;
export const MIN_EARLY_STOP_RECOGNIZED = 3;
export const LOW_MARGINAL_IG_BITS = 0.02;
export const TWIN_CONVERGED_TOP_PROB = 0.65;
export const TWIN_CONVERGED_RATIO = 2.5;
export const TWIN_CONVERGED_MAX_REG_ENTROPY = 0.65;
export const REGION_CONVERGED_MIN_STEPS = 7;
export const REGION_CONVERGED_MAX_ENTROPY = 0.35;
export const REGION_CONVERGED_MAX_IG = 0.2;
export const INSUFFICIENT_ENTROPY_REDUCTION = 0.01;
export const PROB_TOL = 1e-12;
export const XLOG2_EPS = 1e-15;

export interface StoppingParams {
	maxSteps: number;
	minEarlyStopSteps: number;
	minEarlyStopRecognized: number;
	lowMarginalIgBits: number;
	twinConvergedTopProb: number;
	twinConvergedRatio: number;
	twinConvergedMaxRegEntropy: number;
	regionConvergedMinSteps: number;
	regionConvergedMaxEntropy: number;
	regionConvergedMaxIg: number;
}

export const DEFAULT_STOPPING_PARAMS: StoppingParams = {
	maxSteps: MAX_STEPS,
	minEarlyStopSteps: MIN_EARLY_STOP_STEPS,
	minEarlyStopRecognized: MIN_EARLY_STOP_RECOGNIZED,
	lowMarginalIgBits: LOW_MARGINAL_IG_BITS,
	twinConvergedTopProb: TWIN_CONVERGED_TOP_PROB,
	twinConvergedRatio: TWIN_CONVERGED_RATIO,
	twinConvergedMaxRegEntropy: TWIN_CONVERGED_MAX_REG_ENTROPY,
	regionConvergedMinSteps: REGION_CONVERGED_MIN_STEPS,
	regionConvergedMaxEntropy: REGION_CONVERGED_MAX_ENTROPY,
	regionConvergedMaxIg: REGION_CONVERGED_MAX_IG,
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
	diagnostics: {
		u_q: number;
		m_q: number;
		nValid: number;
		clusterEntropyBits: number;
		raoQuadraticEntropy: number;
		lcDiversityQ1: number;
	};
}

export interface BundleParticipant {
	anonCode: string;
	bundesland: string;
	ort: string | null;
	plz?: string | null;
	lat?: number | null;
	lon?: number | null;
	plz?: string | null;
	lat?: number | null;
	lon?: number | null;
	dialectName: string | null;
	birthDecade: string | null;
	answeredCount: number;
	signatureWords: SignatureWord[];
}

export interface BundleParticipantsFile {
	form: "FB1" | "FB2";
	count: number;
	nQuestions: number;
	regionPriors: Record<string, number>;
	participants: BundleParticipant[];
}

export interface LoadedFormBundle {
	form: "FB1" | "FB2";
	questions: BundleQuestion[];
	questionIndexById: Map<string, number>;
	participants: BundleParticipant[];
	regionPriors: Record<string, number>;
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
	bundesland: string;
	ort: string | null;
	plz: string | null;
	lat: number | null;
	lon: number | null;
	dialectName: string | null;
	birthDecade: string | null;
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
): StopDecision {
	const n = p.length;
	const maxEnt = n > 1 ? Math.log2(n) : 1;
	const hT = entropyBits(p);
	const entropyReduction = maxEnt > 0 ? Math.max(0, 1 - hT / maxEnt) : 0;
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

	let reason: StopReason | null = null;
	if (steps >= params.maxSteps) {
		reason = "max_steps";
	} else if (!hasUnasked) {
		reason = "no_more_questions";
	} else if (
		steps >= params.minEarlyStopSteps &&
		recognizedCount >= params.minEarlyStopRecognized
	) {
		if (maxIg < params.lowMarginalIgBits) {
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
			maxIg < params.regionConvergedMaxIg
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
	let p: Float64Array = new Float64Array(n);
	p.fill(1 / n);

	const simConfig = bundle.similarityConfig ?? DEFAULT_SIMILARITY_CONFIG;
	const temperature = bundle.temperature ?? 1.0;
	const stoppingParams = overrideStoppingParams ?? bundle.stoppingParams ?? DEFAULT_STOPPING_PARAMS;

	const asked = new Set<number>();
	const sigParts: string[] = [];
	const historySummary: ReplayedAnswerSummary[] = [];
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

	let bestQIdx: number | null = null;
	let bestIg = -1;
	for (let qIdx = 0; qIdx < nQuestions; qIdx++) {
		if (asked.has(qIdx)) continue;
		const q = bundle.questions[qIdx]!;
		const ig = expectedIG(p, bundle.answers, nQuestions, qIdx, q.C, bundle.rowEntropies[qIdx]!);
		if (ig > bestIg) {
			bestIg = ig;
			bestQIdx = qIdx;
		}
	}

	const regionalDistribution = computeRegionalDistribution(p, bundle.participants);
	const regionalLift = computeRegionalLift(regionalDistribution, bundle.regionPriors);
	const maxIg = bestQIdx !== null ? bestIg : 0;

	const stopDecision = evaluateStopping(
		p,
		steps,
		recognizedCount,
		bestQIdx !== null,
		maxIg,
		regionalDistribution,
		stoppingParams,
	);

	const answersSig = sigParts.join("|");
	const topIndices = stopDecision.insufficientData
		? []
		: rankLiveTopTwins(p, bundle.participants, answersSig, 3);

	const topTwins: RankedTwin[] = topIndices.map((idx) => {
		const part = bundle.participants[idx]!;
		let shared = 0;
		let comparable = 0;
		for (const item of historySummary) {
			if (item.outcomeType !== "recognized" || item.outcomeCode === null) continue;
			const qIdx = bundle.questionIndexById.get(item.questionId);
			if (qIdx === undefined) continue;
			const twinVal = bundle.answers[idx * nQuestions + qIdx]!;
			if (twinVal !== NA_CODE) {
				comparable++;
				if (twinVal === item.outcomeCode) {
					shared++;
				}
			}
		}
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
			probability: p[idx]!,
			bundesland: part.bundesland,
			ort: part.ort,
			dialectName: part.dialectName,
			birthDecade: part.birthDecade,
			answeredCount: part.answeredCount,
			signatureWords: part.signatureWords,
			sharedAnswersCount: shared,
			comparableAnswersCount: comparable,
		};
	});

	return {
		posterior: p,
		steps,
		recognizedCount,
		answersSig,
		historySummary,
		nextQuestionIdx: stopDecision.shouldStop ? null : bestQIdx,
		nextQuestionIg: maxIg,
		stopDecision,
		regionalDistribution,
		regionalLift,
		topTwins,
	};
}
