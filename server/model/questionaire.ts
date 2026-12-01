import * as v from "valibot";

import type { SignatureWord, StopReason, TwinGender } from "../quiz/engine";

export type Question = {
	type: "question";

	// Fragebogen
	fb: number;
	// Fragenummer
	id: number;
	// Antworkcode
	code: string;
	// Stimulus_media
	image: string;
	// Stimulus_text
	text: string;
	// Zielvariable
	variable: string;
	// last user supplied answer, cleaned string
	last_answer_cleaned?: string;
};

export type Result = {
	type: "result";

	// Ort_Name_Normalized
	location: string;

	// F0001
	gender: string;

	// F0002
	birthyear: number;
};

export type { SignatureWord, StopReason, TwinGender };

export const formIdSchema = v.picklist(["FB1", "FB2"]);
export type FormId = v.InferOutput<typeof formIdSchema>;

export const historyEntrySchema = v.object({
	questionId: v.pipe(v.string(), v.nonEmpty(), v.maxLength(32)),
	rawText: v.optional(v.pipe(v.string(), v.maxLength(300))),
	cleanedText: v.optional(v.pipe(v.string(), v.maxLength(300))),
	skip: v.optional(v.boolean()),
});

export type QuizHistoryEntry = v.InferOutput<typeof historyEntrySchema>;

export const nextQuizRequestSchema = v.object({
	form: v.optional(formIdSchema),
	version: v.optional(v.pipe(v.string(), v.maxLength(64))),
	history: v.optional(v.pipe(v.array(historyEntrySchema), v.maxLength(50)), []),
});

export type NextQuizRequest = v.InferOutput<typeof nextQuizRequestSchema>;

export interface QuizQuestionDTO {
	id: string;
	frNum: string;
	form: FormId;
	variable: string;
	text: string;
	image: string;
	isSentencePrompt: boolean;
	expectedInfoGain: number;
}

export interface LastAnswerFeedback {
	questionId: string;
	rawText: string;
	cleanedText: string;
	outcomeType: "recognized" | "ambig" | "unrec" | "skipped";
	matchedVariant: string | null;
	usedLlm: boolean;
}

export interface RegionScoreItem {
	bundesland: string;
	probability: number;
	lift: number;
}

export interface TwinDTO {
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
	sharedAnswersCount: number;
	comparableAnswersCount: number;
	signatureWords: SignatureWord[];
}

export interface AnswerComparisonItem {
	questionId: string;
	variable: string;
	image: string;
	userRawText: string;
	userMatchedVariant: string | null;
	outcomeType: "recognized" | "ambig" | "unrec" | "skipped";
	twinVariant: string | null;
	matched: boolean;
	sameVariantPercentage: number | null;
}

export interface QuizProgressDTO {
	entropyReduction: number;
	regionalConfidence: number;
	recognizedCount: number;
	topRegions: RegionScoreItem[];
}

export interface QuizQuestionResponse {
	status: "question";
	form: FormId;
	version: string;
	step: number;
	maxSteps: number;
	question: QuizQuestionDTO;
	lastAnswer: LastAnswerFeedback | null;
	progress: QuizProgressDTO;
}

export interface QuizResultResponse {
	status: "result";
	form: FormId;
	version: string;
	stopReason: StopReason;
	insufficientData: boolean;
	stepsTaken: number;
	maxSteps: number;
	recognizedCount: number;
	entropyReduction: number;
	regionalConfidence: number;
	lastAnswer: LastAnswerFeedback | null;
	twins: TwinDTO[];
	regions: RegionScoreItem[];
	answerComparison: AnswerComparisonItem[];
}

export type QuizResponse = QuizQuestionResponse | QuizResultResponse;
