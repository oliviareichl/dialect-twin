<script lang="ts" setup>
import type { step } from "../../server/ds/session";
import type { History } from "../../server/model/questionaire";
import { sentenceAnswer } from "../../shared/utils/sentence-answer";

const t = useTranslations();
usePageMetadata({ title: t("Quiz.title") });
const session = ref<ReturnType<typeof step>>();
const history = ref<History>([]);
const answer = ref("");
const extracted = ref("");
const busy = ref(false);
const error = ref("");
const stale = ref(false);

async function advance(action: "start" | "answer" | "skip") {
	if (busy.value) return;
	const current = session.value;
	if (action !== "start" && current?.status !== "question") return;
	let updated: History = [];
	if (action !== "start" && current?.status === "question") {
		const id = current.question.id;
		const text =
			action === "answer" && current.question.sentence
				? sentenceAnswer(answer.value, extracted.value)
				: answer.value;
		if (text === null) {
			error.value = t("Quiz.extractError");
			return;
		}
		updated = [...history.value, action === "skip" ? { id, skip: true } : { id, text }];
	}
	busy.value = true;
	error.value = "";
	try {
		const result = await $fetch("/api/questionaire/next", {
			method: "POST",
			body:
				action === "start"
					? {}
					: { version: current!.version, form: current!.form, history: updated },
		});
		session.value = result;
		history.value = updated;
		answer.value = "";
		extracted.value = "";
		stale.value = false;
	} catch (cause) {
		stale.value = cause instanceof Error && "statusCode" in cause && cause.statusCode === 409;
		error.value = t(stale.value ? "Quiz.changed" : "Quiz.unavailable");
	} finally {
		busy.value = false;
	}
}
</script>

<template>
	<MainContent class="container grid content-start gap-y-8 py-8">
		<PageTitle>{{ t("Quiz.title") }}</PageTitle>
		<div v-if="session?.status === 'question' && !stale" class="grid max-w-xl gap-4">
			<p>{{ t("Quiz.progress", { n: history.length + 1 }) }}</p>
			<h2 class="text-xl font-semibold">{{ session.question.text }}</h2>
			<img
				:src="session.question.image + '?v=' + session.question.sha256"
				:alt="t('Quiz.image')"
				class="max-h-80 object-contain"
			/>
			<form class="grid gap-4" @submit.prevent="advance('answer')">
				<label class="grid gap-1"
					>{{ t("Quiz.answer") }}
					<input v-model="answer" maxlength="2048" class="rounded border p-2" />
				</label>
				<label v-if="session.question.sentence" class="grid gap-1"
					>{{ t("Quiz.extract") }}
					<input v-model="extracted" maxlength="2048" class="rounded border p-2" />
				</label>
				<div class="flex gap-4">
					<button type="submit" :disabled="busy" class="rounded border px-4 py-2">
						{{ t("Quiz.next") }}
					</button>
					<button type="button" :disabled="busy" @click="advance('skip')">
						{{ t("Quiz.skip") }}
					</button>
				</div>
			</form>
		</div>
		<div v-else class="grid justify-items-start gap-4">
			<p v-if="session?.status === 'twin'">{{ t("Quiz.result", session.twin) }}</p>
			<p v-if="session?.status === 'insufficient_signal'">{{ t("Quiz.insufficient") }}</p>
			<button
				type="button"
				:disabled="busy"
				class="rounded border px-4 py-2"
				@click="advance('start')"
			>
				{{ t(session ? "Quiz.restart" : "Quiz.start") }}
			</button>
		</div>
		<p v-if="error" role="alert">{{ error }}</p>
	</MainContent>
</template>
