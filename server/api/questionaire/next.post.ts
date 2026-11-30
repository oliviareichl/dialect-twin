import { readFile } from "node:fs/promises";

import { createError, defineEventHandler, readBody } from "nuxt/server";
import * as v from "valibot";

import { step } from "../../ds/session";
import { validateBundle, requestSchema } from "../../model/questionaire";

let model: Promise<ReturnType<typeof validateBundle>> | undefined;

export default defineEventHandler(async (event) => {
	event.res.headers.set("Cache-Control", "no-store");
	const request = v.safeParse(requestSchema, await readBody(event));
	if (!request.success) throw createError({ status: 400, message: "Invalid quiz request" });
	model ??= readFile(process.env.DIALECT_TWIN_BUNDLE ?? "data/bundle.json", "utf8")
		.then((raw) => validateBundle(JSON.parse(raw)))
		.catch(() => {
			model = undefined;
			throw createError({ status: 503, message: "Quiz model unavailable" });
		});
	const bundle = await model;
	if ("version" in request.output && request.output.version !== bundle.version)
		throw createError({ status: 409, message: "Quiz model changed" });
	try {
		return step(bundle, request.output);
	} catch (error) {
		if (error instanceof RangeError) throw createError({ status: 400, message: error.message });
		throw error;
	}
});
