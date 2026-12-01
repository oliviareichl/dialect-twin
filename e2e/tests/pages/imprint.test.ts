import { createUrl } from "@acdh-oeaw/lib";

import { expect, test } from "~/e2e/lib/test";

test.describe("imprint page", () => {
	const imprintServiceUrl = String(
		createUrl({ baseUrl: process.env.NUXT_PUBLIC_APP_IMPRINT_SERVICE_BASE_URL!, pathname: "/**" }),
	);

	for (const { status, title } of [
		{ status: 404, title: "Seite nicht gefunden" },
		{ status: 503, title: "Etwas ist schief gelaufen!" },
	] as const) {
		test(`should show an error when the imprint service returns ${String(status)}`, async ({
			createIndexPage,
		}) => {
			const { indexPage } = await createIndexPage();
			const { page } = indexPage;

			await page.route(imprintServiceUrl, (route) => {
				return route.fulfill({ status, body: "Upstream service error" });
			});
			await indexPage.goto();
			await expect(page.getByRole("combobox", { name: "Farbschema ändern" })).toBeVisible();
			await page.getByRole("link", { name: "Impressum" }).click();

			await expect(page.getByRole("heading", { name: title })).toBeVisible();
		});
	}

	test("should show an error when the imprint service cannot be reached", async ({
		createIndexPage,
	}) => {
		const { indexPage } = await createIndexPage();
		const { page } = indexPage;

		await page.route(imprintServiceUrl, (route) => {
			return route.abort("connectionrefused");
		});
		await indexPage.goto();
		await expect(page.getByRole("combobox", { name: "Farbschema ändern" })).toBeVisible();
		await page.getByRole("link", { name: "Impressum" }).click();

		await expect(page.getByRole("heading", { name: "Etwas ist schief gelaufen!" })).toBeVisible();
		await expect(page.getByRole("main")).toContainText("502");
	});

	test("should have document title", async ({ createImprintPage }) => {
		const { imprintPage } = await createImprintPage();
		await imprintPage.goto();

		await expect(imprintPage.page).toHaveTitle("Impressum | ACDH App");
	});

	test("should have imprint text", async ({ createImprintPage }) => {
		const { imprintPage } = await createImprintPage();
		await imprintPage.goto();

		await expect(imprintPage.page.getByRole("main")).toContainText("Offenlegung");
	});

	test("should not have any automatically detectable accessibility issues", async ({
		createAccessibilityScanner,
		createImprintPage,
	}) => {
		const { imprintPage } = await createImprintPage();
		await imprintPage.goto();

		const { getViolations } = await createAccessibilityScanner();
		expect(await getViolations()).toStrictEqual([]);
	});

	test.describe("should not have visible changes", () => {
		test.use({ colorScheme: "light" });

		test("in light mode", async ({ createImprintPage }) => {
			const { imprintPage } = await createImprintPage();
			await imprintPage.goto();

			await expect(imprintPage.page).toHaveScreenshot();
		});
	});

	test.describe("should not have visible changes", () => {
		test.use({ colorScheme: "dark" });

		test("in dark mode", async ({ createImprintPage }) => {
			const { imprintPage } = await createImprintPage();
			await imprintPage.goto();

			await expect(imprintPage.page).toHaveScreenshot();
		});
	});
});
