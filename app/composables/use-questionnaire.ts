import type {
	FormId,
	LastAnswerFeedback,
	NextQuizRequest,
	QuizHistoryEntry,
	QuizProgressDTO,
	QuizQuestionDTO,
	QuizResponse,
	QuizResultResponse,
} from "~/server/model/questionaire";

export type FormSelection = "random" | FormId;

export function useDialectQuiz() {
	const pending = ref(false);
	const errorMessage = ref<string | null>(null);

	const preferredForm = ref<FormSelection>("random");
	const activeForm = ref<FormId | null>(null);
	const bundleVersion = ref<string | null>(null);
	const history = ref<QuizHistoryEntry[]>([]);

	const step = ref(1);
	const maxSteps = ref(10);
	const question = ref<QuizQuestionDTO | null>(null);
	const progress = ref<QuizProgressDTO>({
		entropyReduction: 0,
		regionalConfidence: 0,
		recognizedCount: 0,
		topRegions: [],
	});
	const lastAnswer = ref<LastAnswerFeedback | null>(null);
	const result = ref<QuizResultResponse | null>(null);

	async function postStep(payload: NextQuizRequest): Promise<QuizResponse> {
		return await $fetch<QuizResponse>("/api/questionaire/next", {
			method: "POST",
			body: payload,
		});
	}

	function applyResponse(res: QuizResponse) {
		activeForm.value = res.form;
		bundleVersion.value = res.version;
		maxSteps.value = res.maxSteps;
		lastAnswer.value = res.lastAnswer;

		// Cache server-cleaned answer on the newest history item so LLM isn't re-called on later steps
		if (res.lastAnswer && history.value.length > 0) {
			const latest = history.value[history.value.length - 1];
			if (latest && latest.questionId === res.lastAnswer.questionId) {
				latest.cleanedText = res.lastAnswer.cleanedText;
			}
		}

		if (res.status === "result") {
			result.value = res;
			question.value = null;
			step.value = res.stepsTaken;
		} else {
			result.value = null;
			question.value = res.question;
			step.value = res.step;
			progress.value = res.progress;
		}
	}

	async function startSession(formChoice?: FormSelection) {
		if (formChoice) {
			preferredForm.value = formChoice;
		}
		pending.value = true;
		errorMessage.value = null;
		history.value = [];
		result.value = null;
		lastAnswer.value = null;
		activeForm.value = null;
		bundleVersion.value = null;
		progress.value = {
			entropyReduction: 0,
			regionalConfidence: 0,
			recognizedCount: 0,
			topRegions: [],
		};

		try {
			const payload: NextQuizRequest = {
				history: [],
				...(preferredForm.value !== "random" ? { form: preferredForm.value } : {}),
			};
			const res = await postStep(payload);
			applyResponse(res);
		} catch (err) {
			console.error("Could not start quiz session:", err);
			errorMessage.value =
				"Das Dialekt-Quiz konnte nicht geladen werden. Bitte versuche es erneut.";
		} finally {
			pending.value = false;
		}
	}

	async function submitAnswer(rawText: string) {
		if (!question.value || pending.value) return;
		const trimmed = rawText.trim();
		if (!trimmed) return;

		await advance({
			questionId: question.value.id,
			rawText: trimmed,
		});
	}

	async function skipQuestion() {
		if (!question.value || pending.value) return;
		await advance({
			questionId: question.value.id,
			skip: true,
		});
	}

	async function advance(entry: QuizHistoryEntry) {
		pending.value = true;
		errorMessage.value = null;
		const nextHistory = [...history.value, entry];

		try {
			const payload: NextQuizRequest = {
				history: nextHistory,
				...(activeForm.value ? { form: activeForm.value } : {}),
				...(bundleVersion.value ? { version: bundleVersion.value } : {}),
			};
			const res = await postStep(payload);
			history.value = nextHistory;
			applyResponse(res);
		} catch (err: unknown) {
			const status =
				typeof err === "object" && err !== null && "statusCode" in err
					? Number((err as { statusCode?: number }).statusCode)
					: 0;
			if (status === 409) {
				errorMessage.value = "Das Modell wurde aktualisiert. Das Quiz wird neu gestartet.";
				await startSession();
			} else {
				console.error("Could not submit answer:", err);
				errorMessage.value =
					"Deine Antwort konnte gerade nicht verarbeitet werden. Bitte versuche es erneut.";
			}
		} finally {
			pending.value = false;
		}
	}

	return {
		preferredForm,
		activeForm,
		step,
		maxSteps,
		question,
		progress,
		lastAnswer,
		result,
		pending,
		errorMessage,
		startSession,
		submitAnswer,
		skipQuestion,
	};
}
