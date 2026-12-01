<script lang="ts" setup>
import { createUrl, isNonEmptyString, removeTrailingSlash } from "@acdh-oeaw/lib";
import inter from "@fontsource-variable/inter/files/inter-latin-standard-normal.woff2?url";
import type { WebSite, WithContext } from "schema-dts";

const env = useRuntimeConfig();
const route = useRoute();

const basePath = removeTrailingSlash(env.app.baseURL);

function withBasePath(pathname: string) {
	if (basePath.length !== 0 && basePath !== "/") {
		return `${basePath}${pathname}`;
	}

	return pathname;
}

const siteTitle = "ACDH App";
const siteDescription = "ACDH App";
const twitterHandle = "@acdh_oeaw";

const canonicalUrl = computed(() => {
	return String(
		createUrl({
			baseUrl: env.public.app.baseUrl,
			pathname: withBasePath(route.path),
		}),
	);
});

useHead({
	htmlAttrs: {
		lang: "de",
	},
	titleTemplate: `%s | ${siteTitle}`,
	title: siteTitle,
	link: computed(() => {
		return [
			{ href: canonicalUrl.value, rel: "canonical" },
			{ href: withBasePath("/favicon.ico"), rel: "icon", sizes: "any" },
			{ href: withBasePath("/icon.svg"), rel: "icon", type: "image/svg+xml", sizes: "any" },
			{ href: withBasePath("/apple-icon.png"), rel: "apple-touch-icon" },
			{ href: withBasePath("/manifest.webmanifest"), rel: "manifest" },
			{ href: inter, rel: "preload", as: "font", type: "font/woff2", crossorigin: "anonymous" },
		];
	}),
	meta: computed(() => {
		const meta = [
			{ name: "description", content: siteDescription },
			{ property: "og:type", content: "website" },
			{ property: "og:title", content: siteTitle },
			{ property: "og:site_name", content: siteTitle },
			{ property: "og:description", content: siteDescription },
			{ property: "og:url", content: canonicalUrl.value },
			{ property: "og:locale", content: "de" },
			{
				property: "og:image",
				content: String(
					createUrl({
						baseUrl: env.public.app.baseUrl,
						pathname: withBasePath("/opengraph-image.png"),
					}),
				),
			},
			{ name: "twitter:card", content: "summary_large_image" },
			{ name: "twitter:creator", content: twitterHandle },
			{ name: "twitter:site", content: twitterHandle },
		];

		if (isNonEmptyString(env.public.app.googleSiteVerification)) {
			meta.push({
				name: "google-site-verification",
				content: env.public.app.googleSiteVerification,
			});
		}

		return meta;
	}),
	script: computed(() => {
		const jsonLd: WithContext<WebSite> = {
			"@context": "https://schema.org",
			"@type": "WebSite",
			name: siteTitle,
			description: siteDescription,
		};

		return [{ type: "application/ld+json", innerHTML: JSON.stringify(jsonLd, safeJsonLdReplacer) }];
	}),
});
</script>

<template>
	<div class="grid min-h-full grid-cols-[minmax(0,1fr)] grid-rows-[auto_1fr_auto] overflow-x-clip">
		<SkipLink target-id="main-content"> Zum Hauptinhalt springen </SkipLink>

		<ErrorBoundary>
			<slot />
		</ErrorBoundary>
	</div>
</template>
