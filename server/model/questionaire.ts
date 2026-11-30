import * as v from "valibot";

const name = v.pipe(v.string(), v.nonEmpty());
const index = v.pipe(v.number(), v.integer(), v.minValue(0));
const form = v.picklist(["FB1", "FB2"]);
const questionId = v.pipe(v.string(), v.regex(/^FB[12]:Fr[1-9]\d*$/));
const question = v.object({
	id: questionId,
	image: v.pipe(v.string(), v.regex(/^\/stimuli\/[a-zA-Z0-9_-]+\.(png|webp|jpe?g)$/)),
	text: name,
	sha256: v.pipe(name, v.regex(/^[0-9a-f]{64}$/)),
	sentence: v.boolean(),
	variants: v.pipe(v.array(name), v.nonEmpty()),
	dictionary: v.record(name, v.nullable(index)),
	recognition: v.pipe(v.number(), v.minValue(0), v.maxValue(1)),
	channel: v.array(v.array(v.pipe(v.number(), v.minValue(Number.MIN_VALUE), v.maxValue(1)))),
});
const panel = v.object({
	questions: v.pipe(v.array(question), v.nonEmpty()),
	candidates: v.pipe(v.array(v.object({ id: name, cells: v.array(index) })), v.minLength(2)),
});
export type Panel = v.InferOutput<typeof panel>;
export type Question = Panel["questions"][number];
export type Form = v.InferOutput<typeof form>;
export const normalize = (text: string) =>
	text
		.normalize("NFC")
		.toLowerCase()
		.replace(/[\p{White_Space}\uFEFF]+/gu, " ")
		.trim();
export const segments = (text: string) => [
	...new Set(
		text
			.split(/[|;/,\n]|[\p{White_Space}\uFEFF]+[-–—][\p{White_Space}\uFEFF]+/u)
			.map(normalize)
			.filter(Boolean),
	),
];

export function validateBundle(input: unknown) {
	const bundle = v.parse(
		v.object({ version: name, forms: v.object({ FB1: panel, FB2: panel }) }),
		input,
	);
	for (const [formId, { questions, candidates }] of Object.entries(bundle.forms)) {
		const ids = new Set<string>();
		for (const q of questions) {
			const size = q.variants.length;
			if (
				!q.id.startsWith(formId + ":") ||
				ids.has(q.id) ||
				new Set(q.variants).size !== size ||
				q.channel.length !== size ||
				q.channel.some(
					(row) => row.length !== size || Math.abs(row.reduce((a, b) => a + b, 0) - 1) > 1e-12,
				) ||
				Object.entries(q.dictionary).some(
					([key, value]) => normalize(key) !== key || (value !== null && value >= size),
				)
			) {
				throw Error("Invalid question " + q.id);
			}
			ids.add(q.id);
		}
		for (const c of candidates) {
			if (
				!c.id.startsWith(formId + ":") ||
				ids.has(c.id) ||
				c.cells.length !== questions.length ||
				c.cells.some((x, j) => x >= questions[j]!.variants.length)
			)
				throw Error("Invalid candidate matrix");
			ids.add(c.id);
		}
	}
	return bundle;
}

const entry = v.union([
	v.strictObject({ id: questionId, text: v.pipe(v.string(), v.maxLength(2048)) }),
	v.strictObject({ id: questionId, skip: v.literal(true) }),
]);
const continuation = v.strictObject({
	form,
	version: name,
	history: v.pipe(v.array(entry), v.maxLength(10)),
});
export const requestSchema = v.union([v.strictObject({}), continuation]);
export type History = v.InferOutput<typeof entry>[];
export type QuizRequest = { form?: never } | v.InferOutput<typeof continuation>;
