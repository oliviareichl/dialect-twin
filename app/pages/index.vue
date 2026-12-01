<script setup lang="ts">
import type { ComponentPublicInstance } from "vue";

import QuestionCard from "@/components/question-card.vue";
import TwinResult from "@/components/twin-result.vue";
import { type FormSelection, useDialectQuiz } from "@/composables/use-questionnaire";

usePageMetadata({
	title: "Startseite",
});

const {
	preferredForm,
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
} = useDialectQuiz();

const { $lenis } = useNuxtApp();

const questionSection = ref<HTMLElement | null>(null);
const questionCardRef = ref<InstanceType<typeof QuestionCard> | null>(null);
const resultSection = ref<HTMLElement | null>(null);
const startButtonRef = ref<HTMLButtonElement | null>(null);
const formButtonRefs = ref<Array<HTMLButtonElement | null>>([]);
const answer = ref("");
const visible = ref(false);
const started = ref(false);
const heroDismissed = ref(false);
const isScrollTransitioning = ref(false);
const isQuizActive = computed(() => started.value && !!question.value && !result.value);

const SCROLL_LOCK_KEYS = new Set([
	"ArrowUp",
	"ArrowDown",
	"PageUp",
	"PageDown",
	"Home",
	"End",
	" ",
]);

function blockUserScrollEvent(event: Event) {
	if (!isScrollTransitioning.value) return;
	if (event.cancelable) {
		event.preventDefault();
	}
}

function blockUserScrollKey(event: KeyboardEvent) {
	if (!isScrollTransitioning.value || !SCROLL_LOCK_KEYS.has(event.key)) return;
	const target = event.target;
	if (
		event.key === " " &&
		(target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement)
	) {
		return;
	}
	event.preventDefault();
}

function setScrollTransitionLock(locked: boolean) {
	isScrollTransitioning.value = locked;
}

function setFormButtonRef(index: number, el: Element | ComponentPublicInstance | null) {
	formButtonRefs.value[index] = el instanceof HTMLButtonElement ? el : null;
}

function getHeroFocusableControls(): Array<HTMLButtonElement> {
	const candidates = [startButtonRef.value, ...formButtonRefs.value];
	return candidates.filter((el): el is HTMLButtonElement => Boolean(el && !el.disabled));
}

function onHeroKeyDown(event: KeyboardEvent) {
	if (
		started.value ||
		result.value ||
		event.key !== "Tab" ||
		event.ctrlKey ||
		event.metaKey ||
		event.altKey
	) {
		return;
	}

	event.preventDefault();

	const controls = getHeroFocusableControls();
	if (controls.length === 0) return;

	const activeEl = document.activeElement;
	const currentIndex = controls.findIndex((el) => el === activeEl);

	const nextIndex =
		currentIndex === -1
			? event.shiftKey
				? controls.length - 1
				: 0
			: event.shiftKey
				? (currentIndex - 1 + controls.length) % controls.length
				: (currentIndex + 1) % controls.length;

	controls[nextIndex]?.focus({ preventScroll: true });
}

// const formOptions: Array<{ value: FormSelection; label: string }> = [
// 	{ value: "random", label: "ZUFÄLLIG" },
// 	{ value: "FB1", label: "FB 1 (41)" },
// 	{ value: "FB2", label: "FB 2 (26)" },
// ];

async function handleSubmit() {
	const current = answer.value.trim();
	if (!current || pending.value) return;
	await submitAnswer(current);
	answer.value = "";
}

async function handleSkip() {
	if (pending.value) return;
	await skipQuestion();
	answer.value = "";
}

async function selectForm(choice: FormSelection) {
	if (choice === preferredForm.value || pending.value) return;
	await startSession(choice);
}

watch(
	() => result.value,
	async (nextResult) => {
		if (nextResult) {
			heroDismissed.value = true;
			await nextTick();
			window.scrollTo({ top: 0, behavior: "instant" });
			$lenis.resize();
			$lenis.scrollTo(0, { immediate: true, force: true });
		}
	},
);

onMounted(async () => {
	window.addEventListener("keydown", onHeroKeyDown);
	window.addEventListener("keydown", blockUserScrollKey);
	window.addEventListener("wheel", blockUserScrollEvent, { passive: false, capture: true });
	window.addEventListener("touchmove", blockUserScrollEvent, { passive: false, capture: true });
	$lenis.stop();
	visible.value = true;
	await startSession();
});

const canStartQuestionnaire = computed(() => !!question.value && !started.value && !pending.value);

function startQuestionnaire() {
	if (!canStartQuestionnaire.value || !questionSection.value) return;

	started.value = true;
	setScrollTransitionLock(true);
	$lenis.resize();
	$lenis.start();

	$lenis.scrollTo(questionSection.value, {
		duration: 1.5,
		lock: true,
		force: true,
		onComplete: async () => {
			heroDismissed.value = true;
			await nextTick();
			window.scrollTo({ top: 0, behavior: "instant" });
			$lenis.resize();
			$lenis.scrollTo(0, { immediate: true, force: true });
			$lenis.stop();
			setScrollTransitionLock(false);
			questionCardRef.value?.focusInput();
		},
	});
}

async function handleRestart() {
	answer.value = "";
	heroDismissed.value = true;
	await startSession(preferredForm.value);
	await nextTick();
	window.scrollTo({ top: 0, behavior: "instant" });
	$lenis.resize();
	$lenis.scrollTo(0, { immediate: true, force: true });
	$lenis.stop();
	questionCardRef.value?.focusInput();
}

onBeforeUnmount(() => {
	setScrollTransitionLock(false);
	window.removeEventListener("keydown", onHeroKeyDown);
	window.removeEventListener("keydown", blockUserScrollKey);
	window.removeEventListener("wheel", blockUserScrollEvent, { capture: true });
	window.removeEventListener("touchmove", blockUserScrollEvent, { capture: true });
	$lenis.start();
});
</script>

<template>
	<MainContent class="text-[#252923]">
		<section
			v-if="!heroDismissed"
			:inert="isQuizActive || Boolean(result)"
			class="relative min-h-svh w-full overflow-hidden"
		>
			<div class="absolute inset-0 z-0">
				<ClientOnly>
					<ModelViewer modelName="austria_map" />
				</ClientOnly>
			</div>

			<div
				class="pointer-events-none relative z-20 flex min-h-svh w-full flex-col justify-between px-5 pb-10 pt-5 sm:static sm:block sm:min-h-0 sm:p-0"
			>
				<div
					class="flex flex-col gap-0.5 font-serif text-[10px] font-semibold tracking-[0.16em] sm:absolute sm:left-[4%] sm:right-[4%] sm:top-6 sm:z-20 sm:flex-row sm:items-center sm:justify-between sm:gap-4 sm:text-[0.8rem] sm:tracking-[0.18em]"
				>
					<span>DIALEKT / ÖSTERREICH</span>
					<span class="text-[#252923]/70 sm:text-[#252923]">EINE REISE DURCH SPRACHVARIANZ</span>
				</div>

				<div
					class="pointer-events-none my-auto flex w-full flex-col py-6 sm:absolute sm:inset-0 sm:z-20 sm:my-0 sm:block sm:overflow-hidden sm:py-0"
				>
					<h1
						class="self-start pl-1 font-['Cormorant_Garamond',serif] text-[clamp(2.35rem,10.5vw,3.5rem)] font-normal leading-[0.88] tracking-[-0.05em] transition-all duration-1000 ease-out sm:absolute sm:left-[7%] sm:top-[13%] sm:max-w-[86%] sm:pl-0 sm:text-[clamp(3.15rem,7.2vw,7.2rem)] sm:leading-[0.85] sm:tracking-[-0.06em]"
						:class="
							visible
								? 'translate-y-0 opacity-100'
								: '-translate-y-6 opacity-0 sm:-translate-y-1/2 sm:opacity-100'
						"
					>
						Finde deinen
					</h1>

					<div
						class="my-2 w-full whitespace-nowrap text-center font-['Bodoni_Moda',serif] text-[clamp(3.25rem,18vw,5.25rem)] font-extrabold leading-[0.82] tracking-[-0.085em] sm:absolute sm:left-1/2 sm:top-[43%] sm:my-0 sm:-translate-x-1/2 sm:-translate-y-1/2 sm:text-[clamp(4.95rem,18vw,16.2rem)] sm:leading-[0.8] sm:tracking-[-0.095em]"
					>
						DIALEKT
					</div>

					<h2
						class="self-end pr-1 font-['Bodoni_Moda',serif] text-[clamp(2.65rem,12vw,4rem)] font-normal italic leading-[0.88] tracking-[-0.065em] transition-all duration-1000 ease-out sm:absolute sm:bottom-[20%] sm:right-[7%] sm:max-w-[86%] sm:pr-0 sm:text-[clamp(3.6rem,9.9vw,9rem)] sm:leading-[0.85] sm:tracking-[-0.075em]"
						:class="
							visible
								? 'translate-y-0 opacity-100'
								: 'translate-y-6 opacity-0 sm:translate-y-1/2 sm:opacity-100'
						"
					>
						Zwilling.
					</h2>
				</div>

				<div
					class="pointer-events-auto flex w-full flex-col items-center gap-3 sm:absolute sm:bottom-[18%] sm:left-[7%] sm:z-20 sm:w-auto sm:items-start sm:pt-4"
				>
					<!-- <div class="flex flex-wrap items-center gap-1.5 font-serif text-[10px] tracking-[0.16em]">
						<button
							v-for="(opt, index) in formOptions"
							:key="opt.value"
							:ref="(el) => setFormButtonRef(index, el)"
							type="button"
							:disabled="pending"
							class="border px-2.5 py-1 transition-all focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#8470ff] focus-visible:ring-offset-1 focus-visible:ring-offset-[#E5E7E7]"
							:class="
								preferredForm === opt.value
									? 'border-[#252923] bg-[#252923] text-[#E5E7E7]'
									: 'border-[#252923]/40 bg-[#E5E7E7]/70 text-[#252923] hover:border-[#252923]'
							"
							@click="selectForm(opt.value)"
						>
							{{ opt.label }}
						</button>
					</div> -->

					<button
						ref="startButtonRef"
						type="button"
						:disabled="pending || !question"
						class="group w-full max-w-xs border border-[#252923] bg-[#E5E7E7]/75 px-6 py-5 font-serif text-sm font-semibold tracking-[0.2em] backdrop-blur-xs transition-all duration-300 hover:bg-[#252923] hover:text-[#E5E7E7] focus-visible:bg-[#252923] focus-visible:text-[#E5E7E7] focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#8470ff] focus-visible:ring-offset-2 focus-visible:ring-offset-[#E5E7E7] disabled:opacity-50 sm:w-auto sm:max-w-full sm:bg-[#E5E7E7]/70 sm:px-7 sm:py-3.5 sm:text-[0.8rem]"
						@click="startQuestionnaire"
					>
						<span class="flex items-center justify-center gap-4 sm:gap-5">
							JETZT STARTEN
							<span class="transition-transform duration-300 group-hover:translate-x-1">→</span>
						</span>
					</button>

					<p v-if="errorMessage && !started" class="font-serif text-xs text-red-800">
						{{ errorMessage }}
					</p>
				</div>
			</div>
		</section>

		<section
			v-if="question"
			ref="questionSection"
			:inert="!isQuizActive"
			class="relative z-10 min-h-[100svh] w-full overflow-hidden bg-[#E5E7E7]"
		>
			<QuestionCard
				ref="questionCardRef"
				v-model:answer="answer"
				:question="question"
				:step="step"
				:max-steps="maxSteps"
				:pending="pending"
				:active="isQuizActive"
				:progress="progress"
				:last-answer="lastAnswer"
				:error-message="errorMessage"
				@submit="handleSubmit"
				@skip="handleSkip"
			/>
		</section>

		<section
			v-if="result"
			ref="resultSection"
			class="relative z-10 w-full overflow-x-clip bg-[#E5E7E7]"
		>
			<TwinResult :result="result" @restart="handleRestart" />
		</section>
	</MainContent>
</template>
