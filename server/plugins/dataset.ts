import { definePlugin } from "nitro";

import { initDataset } from "../ds/questionaire";

/** Load and verify precomputed dialect quiz bundles (FB1 & FB2) into Nitro memory on startup. */
export default definePlugin(async () => {
	try {
		await initDataset();
	} catch (err) {
		console.error("[dialect-bundle] Failed to load bundle on startup:", err);
	}
});
