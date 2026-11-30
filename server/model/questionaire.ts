export type Answer = {
	// Fragebogen
	fb: number;
	// Fragenummer
	id: number;
	// User Answer, replaced in FE by last_answer_cleaned
	text: string;
};

export type Answers = {
	user: Answer[];
};

export type Question = {
	type: "question";

	// Fragebogen
	fb: number;
	// Fragenummer
	id: number;
	// Antworkcode
	code: string;
	// Stimulus_media
	image: string;
	// Stimulus_text
	text: string;
	// Zielvariable
	variable: string;
	// last user supplied answer, cleaned string
	last_answer_cleaned?: string;
};

export type Result = {
	type: "result";

	// Ort_Name_Normalized
	location: string;

	// F0001
	gender: string;

	// F0002
	birthyear: number;
};
