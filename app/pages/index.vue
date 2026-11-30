<script setup lang="ts">
import QuestionCard from "@/components/question-card.vue";
import type { Answer, Answers } from "~/server/model/questionaire";
import type { Question } from "~/server/model/questionaire";

const t = useTranslations();

usePageMetadata({
	title: t("IndexPage.meta.title"),
});

const { getNextQuestion, pending } = useNextQuestion();
const { $lenis } = useNuxtApp();

const question = ref<Question | null>(null);
const questionSection = ref<HTMLElement | null>(null);

const answer = ref("");
const answers = ref<Answer[]>([]);

const submitAnswer = async () => {
	if (!question.value || pending.value) return;

	const currentAnswer = answer.value.trim();

	if (!currentAnswer) return;

	const newAnswer: Answer = {
		fb: question.value.fb,
		id: question.value.id,
		text: currentAnswer,
	};

	const updatedAnswers = [...answers.value, newAnswer];

	console.log("Submitting answer:", updatedAnswers);

	try {
		const nextQuestion = await getNextQuestion({
			user: updatedAnswers,
		});

		answers.value = updatedAnswers;
		question.value = nextQuestion;

		answer.value = "";
	} catch (error) {
		console.error("Could not submit answer:", error);
	}
};
const visible = ref(false);
const started = ref(false);

onMounted(async () => {
	$lenis.stop();
	visible.value = true;

	try {
		question.value = await getNextQuestion({ user: [] });
	} catch (error) {
		console.error("Could not load initial question:", error);
	}
});

const canStartQuestionnaire = computed(() => !!question.value && !started.value && !pending.value);

const startQuestionnaire = () => {
	if (!canStartQuestionnaire.value || !questionSection.value) return;

	started.value = true;
	$lenis.start();

	$lenis.scrollTo(questionSection.value, {
		duration: 1.5,
		onComplete: () => {
			$lenis.stop();
		},
	});
};

onBeforeUnmount(() => {
	$lenis.start();
});
</script>

<template>
	<MainContent class="text-#252923">
		<section class="relative min-h-screen overflow-hidden">
			<div class="absolute inset-0 z-0">
				<ClientOnly>
					<ModelViewer modelName="austria_map" />
				</ClientOnly>
			</div>

			<div
				class="absolute left-[4%] right-[4%] top-7 z-20 flex justify-between font-serif text-[11px] font-semibold tracking-[0.18em] sm:text-sm"
			>
				<span>DIALEKT / ÖSTERREICH</span>
				<span>EINE REISE DURCH SPRACHVARIANZ</span>
			</div>

			<div class="pointer-events-none absolute inset-0 z-20">
				<h1
					class="absolute left-[7%] top-[13%] font-['Cormorant_Garamond',serif] text-[clamp(3.5rem,8vw,8rem)] font-normal leading-[0.85] tracking-[-0.06em] transition-all duration-1000 ease-out"
					:class="visible ? 'translate-y-0' : '-translate-y-1/2'"
				>
					Finde deinen
				</h1>

				<div
					class="absolute left-1/2 top-[43%] w-full -translate-x-1/2 -translate-y-1/2 text-center font-['Bodoni_Moda',serif] text-[clamp(5.5rem,20vw,18rem)] font-extrabold leading-[0.8] tracking-[-0.095em] whitespace-nowrap"
				>
					DIALEKT
				</div>

				<h2
					class="absolute bottom-[20%] right-[7%] font-['Bodoni_Moda',serif] text-[clamp(4rem,11vw,10rem)] font-normal italic leading-[0.85] tracking-[-0.075em] transition-all duration-1000 ease-out"
					:class="visible ? 'translate-y-0' : 'translate-y-1/2'"
				>
					Zwilling.
				</h2>
			</div>

			<div class="absolute bottom-[20%] left-[7%] z-20 flex items-center pt-4">
				<button
					@click="startQuestionnaire"
					:disabled="pending"
					class="group border border-[#252923] px-8 py-4 font-serif text-xs font-semibold tracking-[0.2em] transition-all duration-300 hover:bg-[#252923] hover:text-[#E5E7E7] disabled:opacity-50 sm:text-sm"
				>
					<span class="flex items-center gap-5">
						JETZT STARTEN
						<span class="transition-transform duration-300 group-hover:translate-x-1"> → </span>
					</span>
				</button>
			</div>
		</section>

		<section
			v-if="question"
			ref="questionSection"
			class="relative z-10 min-h-[100svh] w-full overflow-hidden bg-[#E5E7E7]"
		>
			<QuestionCard
				:question="question"
				:currentQuestion="answers.length + 1"
				v-model:answer="answer"
				@submit="submitAnswer"
			/>
		</section>
	</MainContent>
</template>
