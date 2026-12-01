<script setup lang="ts">
import ImageLoader from "@/components/image-loader.vue";
import type {
	LastAnswerFeedback,
	QuizProgressDTO,
	QuizQuestionDTO,
} from "~/server/model/questionaire";

const props = defineProps<{
	question: QuizQuestionDTO;
	step: number;
	maxSteps: number;
	pending: boolean;
	progress: QuizProgressDTO;
	lastAnswer: LastAnswerFeedback | null;
	errorMessage: string | null;
}>();

const answer = defineModel<string>("answer", { default: "" });

const emit = defineEmits<{
	submit: [];
	skip: [];
}>();

const confidencePercent = computed(() =>
	Math.min(100, Math.max(0, Math.round(props.progress.regionalConfidence * 100))),
);

const leadingRegion = computed(() => props.progress.topRegions[0] ?? null);

const feedbackNote = computed(() => {
	const fb = props.lastAnswer;
	if (!fb || fb.outcomeType === "skipped") return null;
	if (fb.outcomeType === "unrec") {
		return `„${fb.rawText}“ kam im Umfrage-Wortschatz nicht vor — kein Problem, wir fragen weiter.`;
	}
	if (fb.outcomeType === "ambig") {
		return `„${fb.rawText}“ passt zu mehreren Varianten — wir grenzen weiter ein.`;
	}
	if (fb.usedLlm && fb.cleanedText !== fb.rawText) {
		return `Extrahiert als „${fb.cleanedText}“${fb.matchedVariant ? ` (${fb.matchedVariant})` : ""}`;
	}
	return null;
});
</script>

<template>
	<section
		class="relative flex h-svh w-full overflow-hidden bg-[#E5E7E7] px-4 py-4 text-[#252923] sm:px-10 sm:py-6"
	>
		<div class="mx-auto flex h-full min-h-0 w-full min-w-0 max-w-6xl flex-col">
			<!-- Question Header & Adaptive Progress -->
			<div class="mb-2 shrink-0 pt-2 sm:mb-4 sm:pt-8">
				<div class="mb-2 flex flex-wrap items-center justify-between gap-2">
					<div
						class="flex flex-wrap items-center gap-2 font-serif text-[10px] font-semibold tracking-[0.2em] sm:gap-3 sm:text-xs"
					>
						<span>FRAGE {{ step }}/{{ maxSteps }}</span>
						<span class="border border-[#252923]/30 px-2 py-0.5 text-[10px] uppercase">
							{{ question.form }}
						</span>
					</div>

					<div
						v-if="progress.recognizedCount > 0"
						class="flex flex-wrap items-center gap-2 font-serif text-[10px] tracking-[0.14em] text-[#252923]/75 sm:gap-3 sm:text-xs sm:tracking-[0.16em]"
					>
						<span v-if="leadingRegion" class="wrap-break-word">
							TENDENZ: {{ leadingRegion.bundesland.toUpperCase() }} ({{
								Math.round(leadingRegion.probability * 100)
							}}%)
						</span>
						<div class="flex items-center gap-2">
							<div class="h-1.5 w-20 overflow-hidden bg-[#252923]/15 sm:w-28">
								<div
									class="h-full bg-[#252923] transition-all duration-500"
									:style="{ width: `${confidencePercent}%` }"
								/>
							</div>
							<span>{{ confidencePercent }}%</span>
						</div>
					</div>
				</div>

				<h2
					class="font-['Cormorant_Garamond',serif] text-2xl leading-[0.98] tracking-[-0.04em] wrap-break-word sm:text-4xl"
				>
					{{ question.text }}
				</h2>

				<p
					v-if="feedbackNote"
					class="mt-2 font-serif text-xs italic text-[#252923]/70 wrap-break-word sm:text-sm"
				>
					{{ feedbackNote }}
				</p>
				<p
					v-if="errorMessage"
					class="mt-2 font-serif text-xs text-red-800 wrap-break-word sm:text-sm"
				>
					{{ errorMessage }}
				</p>
			</div>

			<!-- Stimulus Image -->
			<div
				class="mx-auto flex min-h-0 w-full min-w-0 flex-1 items-center justify-center overflow-hidden sm:mb-4"
			>
				<ClientOnly>
					<ImageLoader :key="question.image" :src="question.image" />
				</ClientOnly>
			</div>

			<!-- Answer Controls -->
			<form
				class="flex shrink-0 flex-col gap-2 pb-2 sm:flex-row sm:gap-3 sm:pb-8"
				@submit.prevent="emit('submit')"
			>
				<input
					v-model="answer"
					type="text"
					:disabled="pending"
					:placeholder="
						question.isSentencePrompt
							? 'Ein Wort / Verb in Ihrem Dialekt ...'
							: 'Ihre Antwort im Dialekt ...'
					"
					autocomplete="off"
					class="w-full min-w-0 flex-1 border border-[#252923]/50 bg-transparent px-4 py-2.5 font-serif text-base italic outline-none transition-colors placeholder:text-[#252923]/40 focus:border-[#252923] disabled:opacity-50 sm:py-3 sm:text-xl"
				/>

				<div class="flex min-w-0 gap-2 sm:gap-3">
					<button
						type="button"
						:disabled="pending"
						class="shrink-0 border border-[#252923]/50 px-3.5 py-2.5 font-serif text-[11px] tracking-[0.12em] text-[#252923] transition-colors hover:border-[#252923] hover:bg-[#252923]/10 disabled:opacity-50 sm:px-5 sm:py-3 sm:text-sm sm:tracking-[0.16em]"
						@click="emit('skip')"
					>
						ÜBERSPRINGEN
					</button>

					<button
						type="submit"
						:disabled="pending || !answer.trim()"
						class="group flex min-w-0 flex-1 items-center justify-center gap-2.5 bg-[#252923] px-4 py-2.5 font-serif text-[11px] tracking-[0.16em] text-[#E5E7E7] transition-colors hover:bg-[#41483e] disabled:opacity-50 sm:flex-none sm:gap-4 sm:px-7 sm:py-3 sm:text-sm sm:tracking-[0.2em]"
					>
						<span>{{ pending ? "PRÜFE ..." : "WEITER" }}</span>
						<span class="transition-transform group-hover:translate-x-1.5">→</span>
					</button>
				</div>
			</form>
		</div>
	</section>
</template>
