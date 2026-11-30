import {
	normalize,
	segments,
	type Panel,
	type Question,
	type History,
} from "../model/questionaire.ts";

export function recognize(q: Question, text: string) {
	const options = new Set<number>();
	const whole = normalize(text);
	const words = Object.hasOwn(q.dictionary, whole) ? [whole] : segments(text);
	for (const word of words) {
		if (!Object.hasOwn(q.dictionary, word)) continue;
		const match = q.dictionary[word];
		if (match === null) return "AMBIG";
		if (match !== undefined) options.add(match);
	}
	if (options.size > 1) return "AMBIG";
	if (!options.size || words.some((word) => !Object.hasOwn(q.dictionary, word))) return "UNREC";
	return [...options][0]!;
}

const entropy = (row: number[]) => -row.reduce((h, p) => h + (p > 0 ? p * Math.log2(p) : 0), 0);

export function gain(panel: Panel, j: number, weights: number[]) {
	const q = panel.questions[j]!;
	if (q.channel.every((row) => row.every((p, a) => p === q.channel[0]![a]))) return 0;
	const mass = q.variants.map(() => 0);
	panel.candidates.forEach((c, i) => {
		const x = c.cells[j]!;
		mass[x] = mass[x]! + weights[i]!;
	});
	const mean = q.variants.map(() => 0);
	let conditional = 0;
	for (const [x, row] of q.channel.entries()) {
		conditional += mass[x]! * entropy(row);
		row.forEach((p, a) => {
			mean[a] = mean[a]! + mass[x]! * p;
		});
	}
	return q.recognition * Math.max(0, entropy(mean) - conditional);
}

export function replay(panel: Panel, history: History) {
	const asked = new Set<string>();
	const evidence: { id: string; j: number; a: number }[] = [];
	for (const entry of history) {
		const j = panel.questions.findIndex((q) => q.id === entry.id);
		if (j < 0 || asked.has(entry.id)) throw RangeError("Question outside bank or already asked");
		asked.add(entry.id);
		const a = "text" in entry ? recognize(panel.questions[j]!, entry.text) : null;
		if (typeof a === "number") evidence.push({ id: entry.id, j, a });
	}
	evidence.sort((a, b) => (a.id < b.id ? -1 : 1));
	const logs = panel.candidates.map((c) =>
		evidence.reduce(
			(w, { j, a }) => w + Math.log(panel.questions[j]!.channel[c.cells[j]!]![a]!),
			0,
		),
	);
	const max = logs.reduce((a, b) => Math.max(a, b));
	const relative = logs.map((w) => Math.exp(w - max));
	const total = relative.reduce((a, b) => a + b);
	const weights = relative.map((w) => w / total);
	const ranking = panel.candidates
		.map((c, i) => ({ id: c.id, weight: weights[i]!, cells: c.cells }))
		.sort((a, b) => b.weight - a.weight || (a.id < b.id ? -1 : 1));
	const winner = ranking[0]!;
	const twin = evidence.length
		? {
				id: winner.id,
				comparable: evidence.length,
				shared: evidence.filter(({ j, a }) => winner.cells[j] === a).length,
			}
		: null;
	let next: Question | undefined;
	let best = -Infinity;
	if (history.length < 10)
		panel.questions.forEach((q, j) => {
			if (asked.has(q.id)) return;
			const score = gain(panel, j, weights);
			if (score > best || (score === best && next && q.id < next.id)) {
				next = q;
				best = score;
			}
		});
	return { weights, ranking, twin, next };
}
