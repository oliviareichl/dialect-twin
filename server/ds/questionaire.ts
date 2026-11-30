import { access, readdir, readFile } from "node:fs/promises";
import { basename, extname, join, resolve } from "node:path";

import { parse } from "csv-parse/sync";

import { dhinfraChatCompletion } from "~/server/ds/dhinfra";

import type { Question, Answer, Result } from "../model/questionaire";

export type Row = Record<string, string>;
export type Dataset = Record<string, Row[]>;

// TODO configuration
function getDataDir() {
	return resolve(join(process.cwd(), "data"));
}

let loadPromise: Promise<Dataset> | null = null;

// singleton init
export function initDataset(): Promise<Dataset> {
	if (!loadPromise) {
		loadPromise = loadAll().catch((err) => {
			throw err;
		});
	}
	return loadPromise;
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

function getStimuliDir() {
	return resolve(join(process.cwd(), "public", "stimuli"));
}

const STIMULI_EXTENSIONS = [".jpg", ".jpeg", ".png", ".webp"] as const;

async function getImage(file: number, fragenummer: string): Promise<string> {
	const name = fragenummer.trim();
	if (!name || !/^[A-Za-z0-9_-]+$/.test(name)) return "";

	const stem = file === 2 ? `${name}_2` : name;
	const stimuliDir = getStimuliDir();

	for (const ext of STIMULI_EXTENSIONS) {
		const filename = `${stem}${ext}`;
		try {
			await access(join(stimuliDir, filename));
			return `/stimuli/${filename}`;
		} catch {
			// Try next extension.
		}
	}

	return "";
}

async function formatRow(file: number, id: number, row: Row): Promise<Question> {
	return {
		type: "question",
		fb: file,
		id: id,
		code: row[file == 1 ? "Antwordcode_Dialektal" : "Antwordcode_Dialekt_UGS"] ?? "",
		image: await getImage(file, row["Fragenummer"] ?? ""),
		variable: row["Zielvariable"] ?? "",
		text: row["Stimulus_Text"] ?? "",
	};
}

// TODO intelligent question selection
// user: user supplied answers
export async function nextQuestion(user: Answer[]): Promise<Question | Result | {}> {
	// get dataset from loader
	const dataset = await getDataset();
	// Fragebogen 1 or Fragebogen 2
	const file = 1;
	const filename = getFilename(file);

	let cleaned_user_answer = null;

	// nothing if empty
	if (!dataset[filename]?.length) return {};
	if (user.length > 0) {
		const lastAnswer = user[user.length - 1];
		if (lastAnswer) {
			cleaned_user_answer = await cleanFunction(lastAnswer.fb, lastAnswer.id, lastAnswer.text);
		}
	}

	// calculate dialect twin
	// IF - dialect twin found return Result

	// HACK: for debugging random selection
	const id = Math.floor(Math.random() * dataset[filename]?.length);
	const row = dataset[filename][id];
	if (!row) return {};
	let next_question = await formatRow(file, id, row);
	if (cleaned_user_answer) next_question.last_answer_cleaned = cleaned_user_answer;
	return next_question;
}

async function cleanFunction(file: number, id: number, answer: string): Promise<string> {
	const dataset = await getDataset();
	const question_row = dataset[getFilename(file)]?.find((r) => {
		return Number.parseInt(r["id"] ?? "") == id;
	});
	if (!question_row) return "";
	const question = question_row["Stimulus_Text"];
	const data = await dhinfraChatCompletion({
		model: "deepseek-v4.1-flash",
		reasoning_effort: "none",
		messages: [
			{
				role: "user",
				content: `Ich gebe dir eine Frag und eine Antwort. Extrahiere aus der Antwort das von der Frage beschriebene Nomen oder Verb in Infinitivform.
				Falls es sich um Dialekt handelt, versuche Dialek beizubehalten.
				Frage: "${question}";
				Antwort: "${answer}"`,
			},
		],
	});

	if (data.status == 200) {
		const json = await data.json();
		console.log(json);
		return json["choices"][0]["message"]["content"];
	}

	return "";
}

export async function findTwin(_user: Answer[]): Promise<Result> {
	const dataset = await getDataset();
	const ds = dataset["export - LexAT-Datenbasis_FB1"];
	if (!ds?.length) throw Error();
	const row = ds[Math.floor(Math.random() * ds?.length)];
	if (!row) throw Error();
	return {
		type: "result",
		location: row["Ort_Name_Normalized"] ?? "",
		gender: row["F0001"] ?? "",
		birthyear: Number.parseInt(row["F0002"] ?? ""),
	};
}
