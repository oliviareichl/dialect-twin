import { readdir, readFile } from "node:fs/promises";
import { join, basename, extname, resolve } from "node:path";

import { parse } from "csv-parse/sync";

import { dhinfraChatCompletion } from "~/server/ds/dhinfra";

import type { Question } from "../model/questionaire";

export type Row = Record<string, string>;
export type Dataset = Record<string, Row[]>;

// TODO configuration
function getDataDir() {
	return resolve(join(process.cwd(), "data"));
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

// do the work, load and parse data set form CSV
async function loadAll(): Promise<Dataset> {
	const dir = getDataDir();
	const files = (await readdir(dir)).filter((f) => extname(f).toLowerCase() === ".csv");
	const dataset: Dataset = {};

	await Promise.all(
		files.map(async (file) => {
			const content = await readFile(join(dir, file), "utf8");
			const rows: Row[] = parse(content, {
				columns: true,
				skip_empty_lines: true,
				trim: true,
				bom: true,
				delimiter: ",",
			});
			dataset[basename(file, extname(file))] = rows;
			console.log(`[dataset] ${file}: ${rows.length} rows`);
		}),
	);

	console.log(`[dataset] ${files.length} dataset files ${dir} loaded`);
	return dataset;
}

function getFilename(file: number): string {
	return `export - Fragecodes_Variablen_FB${file}`;
}

// dataset factory
export function getDataset(): Promise<Dataset> {
	return initDataset();
}

type LapisPhen = {
	stimulus_media: string;
	id: number;
	phenomenon_name: string;
};

// TODO map zielvariable to actual image file in cloude
async function getImage(file: number, id: number): Promise<string> {
	const data = (await (
		await fetch(
			`https://lapis-backend.lapis-online.at/questions/phen/${(file == 1 ? 0 : 92) + id}`,
			{
				method: "GET",
				headers: { Accept: "application/json" },
			},
		)
	).json()) as LapisPhen;

	return data.stimulus_media;
}

async function formatRow(file: number, row: Row): Promise<Question> {
	return {
		fb: file,
		code: row[file == 1 ? "Antwordcode_Dialektal" : "Antwordcode_Dialekt_UGS"] ?? "",
		image: await getImage(file, Number.parseInt(row["id"] ?? "")),
		variable: row["Zielvariable"] ?? "",
		text: row["Stimulus_Text"] ?? "",
	};
}

// TODO intelligent question selection
// user: user supplied answers
export async function nextQuestion(_user: string[]) {
	// get dataset from loader
	const dataset = await getDataset();
	// Fragebogen 1 or Fragebogen 2
	const file = 1;
	const filename = getFilename(file);
	// nothing if empty
	if (!dataset[filename]?.length) return {};

	// HACK: for debugging random selection
	const elem = Math.floor(Math.random() * dataset[filename]?.length);
	const row = dataset[filename][elem];
	if (!row) return {};
	return formatRow(file, row);
}

async function _cleanFunction(file: number, id: number, answer: string): Promise<string> {
	const dataset = await getDataset();
	const question_row = dataset[getFilename(file)]?.find((r) => {
		return Number.parseInt(r["id"] ?? "") == id;
	});
	if (!question_row) return "";
	const question = question_row["Stimulus_Text"];
	const data = await dhinfraChatCompletion({
		model: "deepseek-v4.1-flash",
		messages: [
			{
				role: "user",
				content: `Ich gebe dir eine Frag und eine Antwort. Extrahiere aus der Antwort das von der Frage beschriebene Nomen oder Verb in Infinitivform.
				Falls es sich um Dialekt handelt versuche Dialek beizubehalten.
				Frage: "${question}}";
				Antwort: "${answer}"`,
			},
		],
	});

	return data["choices"][0]["message"]["content"];
}
