<script setup lang="ts">
import type { ComponentPublicInstance } from "vue";

import QuestionCard from "@/components/question-card.vue";
import TwinResult from "@/components/twin-result.vue";
import { type FormSelection, useDialectQuiz } from "@/composables/use-questionnaire";

const t = useTranslations();

usePageMetadata({
	title: t("IndexPage.meta.title"),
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
const isQuizActive = computed(() => started.value && !!question.value && !result.value);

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

const formOptions: Array<{ value: FormSelection; label: string }> = [
	{ value: "random", label: "ZUFÄLLIG" },
	{ value: "FB1", label: "FB 1 (41)" },
	{ value: "FB2", label: "FB 2 (26)" },
];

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
			await nextTick();
			if (resultSection.value) {
				$lenis.resize();
				$lenis.scrollTo(resultSection.value, {
					duration: 1.0,
					force: true,
				});
			}
		}
	},
);

onMounted(async () => {
	window.addEventListener("keydown", onHeroKeyDown);
	$lenis.stop();
	visible.value = true;
	await startSession();
});

const canStartQuestionnaire = computed(() => !!question.value && !started.value && !pending.value);

function startQuestionnaire() {
	if (!canStartQuestionnaire.value || !questionSection.value) return;

	started.value = true;
	$lenis.start();

	$lenis.scrollTo(questionSection.value, {
		duration: 1.5,
		onComplete: () => {
			$lenis.stop();
			questionCardRef.value?.focusInput();
		},
	});
}

async function handleRestart() {
	answer.value = "";
	await startSession(preferredForm.value);
	await nextTick();
	if (questionSection.value) {
		$lenis.resize();
		$lenis.start();
		$lenis.scrollTo(questionSection.value, {
			duration: 1.0,
			force: true,
			onComplete: () => {
				$lenis.stop();
				questionCardRef.value?.focusInput();
			},
		});
	}
}

onBeforeUnmount(() => {
	window.removeEventListener("keydown", onHeroKeyDown);
	$lenis.start();
});
</script>

<template>
	<MainContent class="text-[#252923]">
		<section
			:inert="isQuizActive || Boolean(result)"
			class="relative min-h-svh w-full overflow-hidden"
		>
			<div class="absolute inset-0 z-0">
				<ClientOnly>
					<ModelViewer modelName="austria_map" />
				</ClientOnly>
			</div>

			<div
				class="absolute left-[4%] right-[4%] top-6 z-20 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 font-serif text-[10px] font-semibold tracking-[0.14em] sm:top-7 sm:text-sm sm:tracking-[0.18em]"
			>
				<span>DIALEKT / ÖSTERREICH</span>
				<span>EINE REISE DURCH SPRACHVARIANZ</span>
			</div>

			<div class="pointer-events-none absolute inset-0 z-20 overflow-hidden">
				<h1
					class="absolute left-[7%] top-[13%] max-w-[86%] font-['Cormorant_Garamond',serif] text-[clamp(2.5rem,8vw,8rem)] font-normal leading-[0.85] tracking-[-0.06em] transition-all duration-1000 ease-out sm:text-[clamp(3.5rem,8vw,8rem)]"
					:class="visible ? 'translate-y-0' : '-translate-y-1/2'"
				>
					Finde deinen
				</h1>

				<div
					class="absolute left-1/2 top-[43%] w-full -translate-x-1/2 -translate-y-1/2 whitespace-nowrap text-center font-['Bodoni_Moda',serif] text-[clamp(3rem,18vw,18rem)] font-extrabold leading-[0.8] tracking-[-0.095em] sm:text-[clamp(5.5rem,20vw,18rem)]"
				>
					DIALEKT
				</div>

				<h2
					class="absolute bottom-[31%] right-[7%] max-w-[86%] font-['Bodoni_Moda',serif] text-[clamp(2.75rem,11vw,10rem)] font-normal italic leading-[0.85] tracking-[-0.075em] transition-all duration-1000 ease-out sm:bottom-[20%] sm:text-[clamp(4rem,11vw,10rem)]"
					:class="visible ? 'translate-y-0' : 'translate-y-1/2'"
				>
					Zwilling.
				</h2>
			</div>

			<div
				class="absolute bottom-[8%] left-[7%] right-[7%] z-20 flex flex-col items-start gap-3 pt-4 sm:bottom-[18%] sm:right-auto"
			>
				<div class="flex flex-wrap items-center gap-1.5 font-serif text-[10px] tracking-[0.16em]">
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
				</div>

				<button
					ref="startButtonRef"
					type="button"
					:disabled="pending || !question"
					class="group max-w-full border border-[#252923] bg-[#E5E7E7]/70 px-6 py-3.5 font-serif text-xs font-semibold tracking-[0.2em] backdrop-blur-xs transition-all duration-300 hover:bg-[#252923] hover:text-[#E5E7E7] focus-visible:bg-[#252923] focus-visible:text-[#E5E7E7] focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#8470ff] focus-visible:ring-offset-2 focus-visible:ring-offset-[#E5E7E7] disabled:opacity-50 sm:px-8 sm:py-4 sm:text-sm"
					@click="startQuestionnaire"
				>
					<span class="flex items-center gap-4 sm:gap-5">
						JETZT STARTEN
						<span class="transition-transform duration-300 group-hover:translate-x-1">→</span>
					</span>
				</button>

				<p v-if="errorMessage && !started" class="font-serif text-xs text-red-800">
					{{ errorMessage }}
				</p>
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
