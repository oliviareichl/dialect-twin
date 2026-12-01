import { assert, createUrl } from "@acdh-oeaw/lib";

import { escape } from "@/utils/safe-json-ld-replacer";
import { expect, test } from "~/e2e/lib/test";

assert(
	process.env.NUXT_PUBLIC_APP_BASE_URL,
	"Missing NUXT_PUBLIC_APP_BASE_URL environment variable.",
);

const baseUrl = process.env.NUXT_PUBLIC_APP_BASE_URL;

test.describe("metadata", () => {
	test("should set a canonical url", async ({ createIndexPage }) => {
		const { indexPage } = await createIndexPage();
		await indexPage.goto();

		// oxlint-disable-next-line playwright/no-raw-locators
		const canonicalUrl = indexPage.page.locator('link[rel="canonical"]');
		await expect(canonicalUrl).toHaveAttribute(
			"href",
			String(createUrl({ baseUrl, pathname: "/" })),
		);
	});

	test("should set document title on not-found page", async ({ page }) => {
		await page.goto("/unknown");
		await expect(page).toHaveTitle("Seite nicht gefunden | ACDH App");
	});

	test("should disallow indexing of not-found page", async ({ page }) => {
		await page.goto("/unknown");

		// oxlint-disable-next-line playwright/no-raw-locators
		const robots = page.locator('meta[name="robots"]');
		await expect(robots).toHaveAttribute("content", "noindex");
	});

	test("should set page metadata", async ({ createIndexPage }) => {
		const { indexPage } = await createIndexPage();
		await indexPage.goto();
		const { page } = indexPage;

		// oxlint-disable-next-line playwright/no-raw-locators
		const ogType = page.locator('meta[property="og:type"]');
		await expect(ogType).toHaveAttribute("content", "website");

		await expect(page).toHaveTitle("Startseite | ACDH App");

		// oxlint-disable-next-line playwright/no-raw-locators
		const metaDescription = page.locator('meta[name="description"]');
		await expect(metaDescription).toHaveAttribute("content", "ACDH App");

		// oxlint-disable-next-line playwright/no-raw-locators
		const ogTitle = page.locator('meta[property="og:title"]');
		await expect(ogTitle).toHaveAttribute("content", "Startseite");

		// oxlint-disable-next-line playwright/no-raw-locators
		const ogDescription = page.locator('meta[property="og:description"]');
		await expect(ogDescription).toHaveAttribute("content", "ACDH App");

		// oxlint-disable-next-line playwright/no-raw-locators
		const ogUrl = page.locator('meta[property="og:url"]');
		await expect(ogUrl).toHaveAttribute("content", String(createUrl({ baseUrl, pathname: "/" })));

		// oxlint-disable-next-line playwright/no-raw-locators
		const ogLocale = page.locator('meta[property="og:locale"]');
		await expect(ogLocale).toHaveAttribute("content", "de");
	});

	test("should add json+ld metadata", async ({ createIndexPage }) => {
		const { indexPage } = await createIndexPage();
		await indexPage.goto();

		// oxlint-disable-next-line playwright/no-raw-locators
		const metadata = await indexPage.page
			.locator('script[type="application/ld+json"]')
			.textContent();

		// oxlint-disable-next-line playwright/prefer-web-first-assertions
		expect(metadata).toBe(
			JSON.stringify({
				"@context": "https://schema.org",
				"@type": "WebSite",
				name: escape("ACDH App"),
				description: escape("ACDH App"),
			}),
		);
	});

	test("should serve an open-graph image", async ({ createIndexPage, request }) => {
		const imagePath = "/opengraph-image.png";

		const { indexPage } = await createIndexPage();
		await indexPage.goto();

		// oxlint-disable-next-line playwright/no-raw-locators
		await expect(indexPage.page.locator('meta[property="og:image"]')).toHaveAttribute(
			"content",
			expect.stringContaining(String(createUrl({ baseUrl, pathname: imagePath }))),
		);

		const response = await request.get(imagePath);
		const status = response.status();
		const contentType = response.headers()["content-type"];

		expect(status).toBe(200);
		expect(contentType).toBe("image/png");
	});
});
