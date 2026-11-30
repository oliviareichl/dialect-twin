import { createError, defineEventHandler, readBody } from "nuxt/server";
import * as v from "valibot";
import {
	BundleUnavailableError,
	findTwin,
	StaleBundleVersionError,
} from "../../ds/questionaire";
import { nextQuizRequestSchema } from "../../model/questionaire";

export default defineEventHandler(async (event) => {
	event.res.headers.set("Cache-Control", "no-store");
	// Use nextquizstep on further down the line to
	/*if (body.user.length > 9) {
		return findTwin(body.user);
	}*/
	// Hand off validation to valibot and use nextQuizRequestSchema
	const rawBody: unknown = await readBody(event).catch(() => ({}));
	const parsed = v.safeParse(nextQuizRequestSchema, rawBody ?? {});
	if (!parsed.success) {
		throw createError({
			statusCode: 400,
			statusMessage: "Invalid questionnaire payload",
			data: { issues: parsed.issues.map((i) => i.message) },
		});
	}

	try {
		return await findTwin(parsed.output);
	} catch (err) {
		if (err instanceof StaleBundleVersionError) {
			throw createError({
				statusCode: 409,
				statusMessage: err.message,
				data: { currentVersion: err.currentVersion },
			});
		}
		if (err instanceof BundleUnavailableError) {
			throw createError({
				statusCode: 503,
				statusMessage: err.message,
			});
		}
		throw err;
	}
});
