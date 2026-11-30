import { readdir, readFile } from "node:fs/promises";
import { join, basename, extname, resolve } from "node:path";

import { parse } from "csv-parse/sync";

import type { Question } from "../model/questionaire";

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
			const rows = parse(content, {
				columns: true,
				skip_empty_lines: true,
				trim: true,
				bom: true,
				delimiter: ",",
			}) as Row[];
			dataset[basename(file, extname(file))] = rows;
			console.log(`[dataset] ${file}: ${rows.length} rows`);
		}),
	);

	console.log(`[dataset] ${files.length} dataset files ${dir} loaded`);
	return dataset;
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

	return data["stimulus_media"];
}

async function formatRow(file: number, row: Row): Promise<Question> {
	return {
		fb: file,
		code: row[file == 1 ? "Antwordcode_Dialektal" : "Antwordcode_Dialekt_UGS"] ?? "",
		image: await getImage(file, Number.parseInt(row["Fragecode"] ?? "")),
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
	const filename = `export - Fragecodes_Variablen_FB${file}`;
	// nothing if empty
	if (!dataset[filename]?.length) return {};

	// HACK: for debugging random selection
	const elem = Math.floor(Math.random() * dataset[filename]?.length);
	const row = dataset[filename][elem];
	if (!row) return {};
	return formatRow(file, row);
}
