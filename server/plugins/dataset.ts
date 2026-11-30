import { definePlugin } from "nitro";

import { initDataset } from "../ds/questionaire";

export default definePlugin(async () => {
	try {
		await initDataset();
	} catch (err) {
		console.error("[dataset] Error in loading:", err);
	}
});
