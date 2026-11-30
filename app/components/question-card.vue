<script setup lang="ts">
import ImageLoader from "@/components/image-loader.vue";
import type { Question } from "~/server/model/questionaire";

defineProps<{
	question: Question;
	currentQuestion: number;
}>();

const answer = defineModel<string>("answer", { default: "" });

const emit = defineEmits<{
	submit: [];
}>();
</script>

<template>
	<section
		class="relative flex h-svh w-full overflow-hidden bg-[#E5E7E7] px-5 py-5 text-[#252923] sm:px-10 sm:py-6"
	>
		<div class="mx-auto flex h-full w-full max-w-6xl min-h-0 flex-col">
			<!-- Question -->
			<div class="mb-3 pt-10 shrink-0 sm:mb-4">
				<p class="mb-2 font-serif text-[10px] font-semibold tracking-[0.2em] sm:text-xs">
					FRAGE {{ currentQuestion }}/10
				</p>

				<h2 class="font-['Cormorant_Garamond',serif] text-4xl leading-[0.95] tracking-[-0.045em]">
					{{ question.text }}
				</h2>
			</div>

			<!-- Image -->
			<div class="mx-auto flex min-h-0 w-full flex-1 items-center justify-center sm:mb-4">
				<ClientOnly>
					<ImageLoader :src="question.image" />
				</ClientOnly>
			</div>

			<!-- Answer -->
			<form
				class="flex pb-10 shrink-0 flex-col gap-2 sm:flex-row sm:gap-3"
				@submit.prevent="emit('submit')"
			>
				<input
					v-model="answer"
					type="text"
					placeholder="Ihre Antwort ..."
					autocomplete="off"
					class="min-w-0 flex-1 border border-[#252923]/50 bg-transparent px-4 py-2.5 font-serif text-base italic outline-none transition-colors placeholder:text-[#252923]/40 focus:border-[#252923] sm:py-3 sm:text-xl"
				/>

				<button
					type="submit"
					class="group flex items-center justify-center gap-6 bg-[#252923] px-8 py-2.5 font-serif text-xs tracking-[0.2em] text-[#E5E7E7] transition-colors hover:bg-[#41483e] sm:py-3 sm:text-sm"
				>
					WEITER
					<span class="transition-transform group-hover:translate-x-2">→</span>
				</button>
			</form>
		</div>
	</section>
</template>
