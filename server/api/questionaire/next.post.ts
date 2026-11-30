import { defineEventHandler, readBody } from "nuxt/server";

import { nextQuestion } from "../../ds/questionaire";
import type { Answers } from "../../model/questionaire";

export default defineEventHandler(async (event) => {
	event.res.headers.set("Cache-Control", "no-store");
	const body = (await readBody(event)) as Answers; // TODO validation

	if (body.user.length > 10) {
		return {};
	}

	return nextQuestion(body.user);
});
