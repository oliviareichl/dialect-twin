import { createUrl, isNonEmptyString } from "@acdh-oeaw/lib";
import { test as base } from "@playwright/test";

import { type AccessibilityScanner, createAccessibilityScanner } from "~/e2e/lib/fixtures/a11y";
import { ImprintPage } from "~/e2e/lib/fixtures/imprint-page";
import { IndexPage } from "~/e2e/lib/fixtures/index-page";

interface Fixtures {
	beforeEachTest: void;

	createAccessibilityScanner: () => Promise<AccessibilityScanner>;
	createImprintPage: () => Promise<{ imprintPage: ImprintPage }>;
	createIndexPage: () => Promise<{ indexPage: IndexPage }>;
}

export const test = base.extend<Fixtures>({
	/** @see {@link https://playwright.dev/docs/test-fixtures#adding-global-beforeeachaftereach-hooks} */
	beforeEachTest: [
		async ({ context }, use) => {
			const baseUrl = process.env.NUXT_PUBLIC_APP_MATOMO_BASE_URL;

			if (isNonEmptyString(baseUrl)) {
				/**
				 * If we were to block loading the actual matomo javascript snippet, we would need to check
				 * if `windows._paq` was pushed to (because no requests to `matomo.php` would be
				 * dispatched).
				 */
				// const scriptUrl = String(createUrl({ baseUrl: baseUrl, pathname: "/matomo.js" }));

				// await context.route(scriptUrl, (route) => {
				// 	return route.fulfill({ status: 200, body: "" });
				// });

				const trackingUrl = String(createUrl({ baseUrl: baseUrl, pathname: "/matomo.php?**" }));

				await context.route(trackingUrl, (route) => {
					return route.fulfill({ status: 204, body: "" });
				});
			}

			await use();
		},
		{ auto: true },
	],

	async createAccessibilityScanner({ page }, use) {
		await use(() => {
			return createAccessibilityScanner(page);
		});
	},

	async createImprintPage({ page }, use) {
		async function createImprintPage() {
			const imprintPage = new ImprintPage(page);
			return { imprintPage };
		}

		await use(createImprintPage);
	},

	async createIndexPage({ page }, use) {
		async function createIndexPage() {
			const indexPage = new IndexPage(page);
			return { indexPage };
		}

		await use(createIndexPage);
	},
});

export { expect } from "@playwright/test";
