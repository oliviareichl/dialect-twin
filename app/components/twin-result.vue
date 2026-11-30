<script setup lang="ts">
import type { QuizResultResponse, StopReason } from "~/server/model/questionaire";

const props = defineProps<{
	result: QuizResultResponse;
}>();

const emit = defineEmits<{
	restart: [];
}>();

const primaryTwin = computed(() => props.result.twins[0] ?? null);
const runnerUpTwins = computed(() => props.result.twins.slice(1));

const stopReasonLabel = computed(() => {
	const map: Record<StopReason, string> = {
		max_steps: "Alle 10 Fragen beantwortet",
		no_more_questions: "Alle verfügbaren Fragen beantwortet",
		low_marginal_ig: "Frühzeitig konvergiert (geringer weiterer Informationsgewinn)",
		twin_converged: "Eindeutiger Dialekt-Zwilling gefunden",
		region_converged: "Region eindeutig eingegrenzt",
		insufficient_signal: "Zu wenige eindeutige Dialekt-Antworten erkannt",
	};
	return map[props.result.stopReason];
});

function formatPercent(val: number): string {
	const pct = val * 100;
	if (pct >= 10) return `${Math.round(pct)}%`;
	if (pct >= 1) return `${pct.toFixed(1)}%`;
	return `${pct.toFixed(2)}%`;
}

function formatLift(val: number): string {
	return `${val.toFixed(1)}×`;
}

console.log(primaryTwin);
console.log(runnerUpTwins)
/*
primaryTwin
Properties:
- anonCode
- answeredCount
- BirthDecade
- bundesland
- comparableAnswersCount
- dialectName
- ort
- probability
- sharedAnswersCount
- signatureWords[]
=> lift: 1.583​
questionId: "FB1:Fr13"
regionalCount: 465
variable: "GIEßKANNE"
word: "Gießkanne"
*/
</script>

<template>
	<section class="min-h-svh w-full bg-[#E5E7E7] px-5 py-14 text-[#252923] sm:px-10 sm:py-16">
	</section>
</template>
