import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join, resolve } from "node:path";

import type {
	AnswerComparisonItem,
	FormId,
	LastAnswerFeedback,
	NextQuizRequest,
	QuizHistoryEntry,
	QuizResponse,
	RegionScoreItem,
	TwinDTO,
} from "../model/questionaire.ts";
import {
	type BundleParticipantsFile,
	type BundleQuestion,
	DEFAULT_STOPPING_PARAMS,
	type LoadedFormBundle,
	MAX_STEPS,
	precomputeRowEntropies,
	type RegionalModelParams,
	replaySession,
	type StoppingParams,
} from "../quiz/engine.ts";
import {
	compilePmiModel,
	DEFAULT_SIMILARITY_CONFIG,
	NA_CODE,
	normalizeDialect,
	type PmiModelJSON,
	type SimilarityConfig,
	type SimilarityWeights,
} from "../quiz/matcher.ts";
import { dhinfraChatCompletion, isDhinfraConfigured } from "./dhinfra.ts";

interface FileRef {
	path: string;
	sha256: string;
}

interface FormManifest {
	form: FormId;
	nQuestions: number;
	nParticipants: number;
	tau?: number;
	tauPolicy?: string;
	meanSelectedTau?: number;
	delta: number;
	temperature?: number;
	similarityWeights?: SimilarityWeights;
	regionalModel?: RegionalModelParams;
	files: {
		questions: FileRef;
		participants: FileRef;
		answers: FileRef;
		pmi?: FileRef;
	};
}

interface BundleManifest {
	schemaVersion: number;
	version: string;
	generatedAt: string;
	maxSteps: number;
	stoppingParams?: StoppingParams;
	forms: Partial<Record<FormId, FormManifest>>;
}

export interface LoadedQuizBundle {
	version: string;
	maxSteps: number;
	generatedAt: string;
	forms: Record<FormId, LoadedFormBundle>;
}

export class StaleBundleVersionError extends Error {
	readonly currentVersion: string;
	constructor(expected: string, actual: string) {
		super(`Bundle version mismatch: client=${actual}, server=${expected}`);
		this.name = "StaleBundleVersionError";
		this.currentVersion = expected;
	}
}

export class BundleUnavailableError extends Error {
	constructor(message: string) {
		super(message);
		this.name = "BundleUnavailableError";
	}
}

function getBundleDir(): string {
	return process.env.DIALECT_TWIN_BUNDLE_DIR
		? resolve(process.env.DIALECT_TWIN_BUNDLE_DIR)
		: resolve(join(process.cwd(), "data", "bundle"));
}

function sha256Hex(buf: Uint8Array): string {
	return createHash("sha256").update(buf).digest("hex");
}

let loadPromise: Promise<LoadedQuizBundle> | null = null;

export function initDataset(): Promise<LoadedQuizBundle> {
	if (!loadPromise) {
		loadPromise = loadBundle().catch((err) => {
			loadPromise = null;
			throw err;
		});
	}
	return loadPromise;
}

export function getLoadedBundle(): Promise<LoadedQuizBundle> {
	return initDataset();
}

async function readVerifiedFile(bundleDir: string, ref: FileRef): Promise<Buffer> {
	const fullPath = join(bundleDir, ref.path);
	const raw = await readFile(fullPath);
	const actualSha = sha256Hex(raw);
	if (actualSha !== ref.sha256) {
		throw new Error(`Checksum mismatch for ${ref.path}: expected ${ref.sha256}, got ${actualSha}`);
	}
	return raw;
}

async function loadForm(
	bundleDir: string,
	fm: FormManifest,
	stoppingParams: StoppingParams,
): Promise<LoadedFormBundle> {
	const [qBuf, pBuf, u8Buf, pmiBuf] = await Promise.all([
		readVerifiedFile(bundleDir, fm.files.questions),
		readVerifiedFile(bundleDir, fm.files.participants),
		readVerifiedFile(bundleDir, fm.files.answers),
		fm.files.pmi ? readVerifiedFile(bundleDir, fm.files.pmi) : Promise.resolve(null),
	]);

	const questions = JSON.parse(qBuf.toString("utf8")) as BundleQuestion[];
	const participantsFile = JSON.parse(pBuf.toString("utf8")) as BundleParticipantsFile;
	const answers = new Uint8Array(u8Buf.buffer, u8Buf.byteOffset, u8Buf.byteLength);

	if (questions.length !== fm.nQuestions) {
		throw new Error(
			`${fm.form}: question count mismatch (${questions.length} vs ${fm.nQuestions})`,
		);
	}
	if (participantsFile.participants.length !== fm.nParticipants) {
		throw new Error(
			`${fm.form}: participant count mismatch (${participantsFile.participants.length} vs ${fm.nParticipants})`,
		);
	}
	if (answers.length !== fm.nParticipants * fm.nQuestions) {
		throw new Error(
			`${fm.form}: answers.u8 byte length mismatch (${answers.length} vs ${fm.nParticipants * fm.nQuestions})`,
		);
	}

	const questionIndexById = new Map<string, number>();
	const rowEntropies: Float64Array[] = [];
	for (let i = 0; i < questions.length; i++) {
		const q = questions[i]!;
		questionIndexById.set(q.id, i);
		rowEntropies.push(precomputeRowEntropies(q.C));
	}

	const pmiModel = pmiBuf
		? compilePmiModel(JSON.parse(pmiBuf.toString("utf8")) as PmiModelJSON)
		: null;
	const similarityConfig: SimilarityConfig = fm.similarityWeights
		? { weights: fm.similarityWeights, pmiModel }
		: DEFAULT_SIMILARITY_CONFIG;

	return {
		form: fm.form,
		questions,
		questionIndexById,
		participants: participantsFile.participants,
		regionPriors: participantsFile.regionPriors,
		knownRegions: participantsFile.knownRegions,
		regionalModelPrior: participantsFile.regionalModelPrior
			? new Float64Array(participantsFile.regionalModelPrior)
			: undefined,
		empKnownRegionPriors: participantsFile.empKnownRegionPriors,
		regionalModel: fm.regionalModel,
		answers,
		rowEntropies,
		temperature: fm.temperature ?? 1.0,
		similarityConfig,
		stoppingParams,
	};
}

async function loadBundle(): Promise<LoadedQuizBundle> {
	const bundleDir = getBundleDir();
	const manifestRaw = await readFile(join(bundleDir, "manifest.json"), "utf8");
	const manifest = JSON.parse(manifestRaw) as BundleManifest;

	if (!manifest.forms.FB1 || !manifest.forms.FB2) {
		throw new Error("Bundle manifest must include both FB1 and FB2 forms");
	}

	const stoppingParams: StoppingParams = {
		...DEFAULT_STOPPING_PARAMS,
		...(manifest.stoppingParams ?? {}),
		maxSteps: manifest.stoppingParams?.maxSteps ?? manifest.maxSteps ?? MAX_STEPS,
	};

	const [fb1, fb2] = await Promise.all([
		loadForm(bundleDir, manifest.forms.FB1, stoppingParams),
		loadForm(bundleDir, manifest.forms.FB2, stoppingParams),
	]);

	const fmtReg = (f: LoadedFormBundle) =>
		f.regionalModel
			? `, regNB(w=${f.regionalModel.regWeight}, T=${f.regionalModel.temperature}, ${f.regionalModel.priorMode})`
			: "";
	console.log(
		`[dialect-bundle] loaded v=${manifest.version} | FB1: ${fb1.questions.length}q/${fb1.participants.length}p (T=${fb1.temperature}, pmi=${fb1.similarityConfig.weights.pmi}${fmtReg(fb1)}) | FB2: ${fb2.questions.length}q/${fb2.participants.length}p (T=${fb2.temperature}, pmi=${fb2.similarityConfig.weights.pmi}${fmtReg(fb2)})`,
	);

	return {
		version: manifest.version,
		maxSteps: stoppingParams.maxSteps,
		generatedAt: manifest.generatedAt,
		forms: { FB1: fb1, FB2: fb2 },
	};
}

function buildRegionList(
	dist: Record<string, number>,
	lift: Record<string, number>,
): RegionScoreItem[] {
	return Object.entries(dist)
		.filter(([region, prob]) => region !== "Unbekannt" && prob > 0.0005)
		.map(([bundesland, probability]) => ({
			bundesland,
			probability,
			lift: lift[bundesland] ?? 1,
		}))
		.sort((a, b) => b.probability - a.probability);
}

async function maybeCleanWithLlm(
	question: BundleQuestion,
	rawAnswer: string,
): Promise<{ cleaned: string; usedLlm: boolean }> {
	const trimmed = rawAnswer.trim();
	if (!trimmed || !isDhinfraConfigured()) {
		return { cleaned: trimmed, usedLlm: false };
	}

	const norm = normalizeDialect(trimmed);
	if (norm && Object.hasOwn(question.exactLookup, norm)) {
		return { cleaned: trimmed, usedLlm: false };
	}

	//const isMultiWord = trimmed.includes(" ");
	//if (!question.isSentencePrompt && !isMultiWord) {
	//	return { cleaned: trimmed, usedLlm: false };
	//}

	const llmResult = await dhinfraChatCompletion({
		model: "deepseek-v4.1-flash",
		resoning_effort: "minimal",
		max_tokens: 256, // 128 seems to suffice, doubling to be safe
		messages: [
			{
				role: "user",
				content:
					`Ich gebe dir eine Frage und eine Antwort aus einer österreichischen Dialektumfrage. ` +
					`Extrahiere ausschließlich das zentrale dialektale Nomen oder Verb (bei Verben in Infinitivform) ` +
					`und behalte die Dialekt-Schreibweise genau bei. Antworte nur mit dem Wort ohne Erklärung.\n` +
					`Frage: "${question.rawText}"\n` +
					`Antwort: "${trimmed}"`,
			},
		],
	});

	if (!llmResult) {
		console.warn("[llm] LLM Clean returned empty.");
		return { cleaned: trimmed, usedLlm: false };
	}

	const cleanedLine = llmResult
		.split(/\r?\n/)[0]
		?.replace(/^["'„“]+|["'„“.,!?;:]+$/g, "")
		.trim();
	if (!cleanedLine || cleanedLine.length > 80) {
		return { cleaned: trimmed, usedLlm: false };
	}

	return { cleaned: cleanedLine, usedLlm: true };
}

export async function findTwin(req: NextQuizRequest): Promise<QuizResponse> {
	let bundle: LoadedQuizBundle;
	try {
		bundle = await getLoadedBundle();
	} catch (err) {
		throw new BundleUnavailableError(
			err instanceof Error ? err.message : "Dialect quiz bundle is unavailable",
		);
	}

	if (req.version && req.version !== bundle.version) {
		throw new StaleBundleVersionError(bundle.version, req.version);
	}

	const selectedForm: FormId = req.form ?? (Math.random() < 0.5 ? "FB1" : "FB2");
	const formBundle = bundle.forms[selectedForm];

	const history: QuizHistoryEntry[] = req.history.map((item) => ({ ...item }));
	let lastUsedLlm = false;

	if (history.length > 0) {
		const latest = history[history.length - 1]!;
		if (!latest.skip && latest.cleanedText === undefined && latest.rawText?.trim()) {
			const qIdx = formBundle.questionIndexById.get(latest.questionId);
			if (qIdx !== undefined) {
				const q = formBundle.questions[qIdx]!;
				const res = await maybeCleanWithLlm(q, latest.rawText);
				latest.cleanedText = res.cleaned;
				lastUsedLlm = res.usedLlm;
			}
		}
	}

	const replay = replaySession(formBundle, history);
	const regions = buildRegionList(replay.regionalDistribution, replay.regionalLift);

	const lastReplayed =
		replay.historySummary.length > 0
			? replay.historySummary[replay.historySummary.length - 1]!
			: null;

	const lastAnswer: LastAnswerFeedback | null = lastReplayed
		? {
				questionId: lastReplayed.questionId,
				rawText: lastReplayed.rawText,
				cleanedText: lastReplayed.cleanedText,
				outcomeType: lastReplayed.outcomeType,
				matchedVariant: lastReplayed.matchedVariant,
				usedLlm: lastUsedLlm,
			}
		: null;

	if (replay.stopDecision.shouldStop || replay.nextQuestionIdx === null) {
		const twins: TwinDTO[] = replay.topTwins.map((t) => ({
			anonCode: t.anonCode,
			probability: t.probability,
			matchScore: t.matchScore,
			tieGroupSize: t.tieGroupSize,
			bundesland: t.bundesland,
			ort: t.ort,
			plz: t.plz,
			lat: t.lat,
			lon: t.lon,
			dialectName: t.dialectName,
			birthDecade: t.birthDecade,
			gender: t.gender,
			isStudent: t.isStudent,
			jobDescription: t.jobDescription,
			answeredCount: t.answeredCount,
			sharedAnswersCount: t.sharedAnswersCount,
			comparableAnswersCount: t.comparableAnswersCount,
			signatureWords: t.signatureWords,
		}));

		const topTwin = replay.topTwins[0] ?? null;
		const nQuestions = formBundle.questions.length;
		const nParticipants = formBundle.participants.length;

		const answerComparison: AnswerComparisonItem[] = replay.historySummary.map((h) => {
			let twinVariant: string | null = null;
			let matched = false;
			let sameVariantPercentage: number | null = null;
			const qIdx = formBundle.questionIndexById.get(h.questionId);
			if (qIdx !== undefined) {
				const q = formBundle.questions[qIdx]!;
				if (topTwin) {
					const v = formBundle.answers[topTwin.participantIdx * nQuestions + qIdx]!;
					if (v !== NA_CODE) {
						twinVariant = q.variants[v] ?? null;
						if (h.outcomeType === "recognized" && h.outcomeCode === v) {
							matched = true;
						}
					}
				}
				if (h.outcomeType === "recognized" && h.outcomeCode !== null) {
					let validCount = 0;
					let sameVariantCount = 0;
					for (let i = 0; i < nParticipants; i++) {
						const v = formBundle.answers[i * nQuestions + qIdx]!;
						if (v !== NA_CODE) {
							validCount++;
							if (v === h.outcomeCode) {
								sameVariantCount++;
							}
						}
					}
					if (validCount > 0) {
						sameVariantPercentage = Math.round((sameVariantCount / validCount) * 10000) / 100;
					}
				}
			}
			return {
				questionId: h.questionId,
				variable: h.variable,
				image: h.image,
				userRawText: h.rawText,
				userMatchedVariant: h.matchedVariant,
				outcomeType: h.outcomeType,
				twinVariant,
				matched,
				sameVariantPercentage,
			};
		});

		return {
			status: "result",
			form: selectedForm,
			version: bundle.version,
			stopReason: replay.stopDecision.stopReason ?? "max_steps",
			insufficientData: replay.stopDecision.insufficientData,
			stepsTaken: replay.steps,
			maxSteps: bundle.maxSteps,
			recognizedCount: replay.recognizedCount,
			entropyReduction: replay.stopDecision.entropyReduction,
			regionalConfidence: replay.regionalConfidence,
			lastAnswer,
			twins,
			regions,
			answerComparison,
		};
	}



	const nextQ = formBundle.questions[replay.nextQuestionIdx]!;
	return {
		status: "question",
		form: selectedForm,
		version: bundle.version,
		step: replay.steps + 1,
		maxSteps: bundle.maxSteps,
		question: {
			id: nextQ.id,
			frNum: nextQ.frNum,
			form: selectedForm,
			variable: nextQ.variable,
			text: nextQ.text,
			image: nextQ.image,
			isSentencePrompt: nextQ.isSentencePrompt,
			expectedInfoGain: replay.nextQuestionIg,
		},
		lastAnswer,
		progress: {
			entropyReduction: replay.stopDecision.entropyReduction,
			regionalConfidence: replay.regionalConfidence,
			recognizedCount: replay.recognizedCount,
			topRegions: regions.slice(0, 3),
		},
	};
}
