import { randomInt } from "node:crypto";

import type { QuizRequest, validateBundle } from "../model/questionaire.ts";
import { replay } from "./questionaire.ts";

export function step(bundle: ReturnType<typeof validateBundle>, input: QuizRequest) {
	const continuing = input.form !== undefined;
	if (continuing && input.version !== bundle.version) throw RangeError("Model version changed");
	const form = continuing ? input.form : randomInt(2) ? "FB1" : "FB2";
	const history = continuing ? input.history : [];
	const { next, twin } = replay(bundle.forms[form], history);
	const session = { form, version: bundle.version };
	if (next) {
		const { id, image, sha256, text, sentence } = next;
		return {
			...session,
			status: "question" as const,
			question: { id, image, sha256, text, sentence },
		};
	}
	if (twin) return { ...session, status: "twin" as const, twin };
	return { ...session, status: "insufficient_signal" as const };
}
