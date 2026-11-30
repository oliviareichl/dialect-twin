import { defineEventHandler, readBody } from "nuxt/server";

import { nextQuestion, findTwin } from "../../ds/questionaire";
import type { Answers } from "../../model/questionaire";

export default defineEventHandler(async (event) => {
	event.res.headers.set("Cache-Control", "no-store");
	const body: Answers = await readBody(event); // TODO validation

	if (body.user.length > 9) {
		return findTwin(body.user);
	}

	return nextQuestion(body.user);
});
