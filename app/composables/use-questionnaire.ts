import type { Answers, Question } from "~/server/model/questionaire";

export const useNextQuestion = () => {
	const pending = ref(false);

	const getNextQuestion = async (answers: Answers) => {
		pending.value = true;

		try {
			const response = await $fetch("/api/questionaire/next", {
				method: "POST",
				body: answers,
			});

			return response as Question;
		} finally {
			pending.value = false;
		}
	};

	return {
		getNextQuestion,
		pending,
	};
};
