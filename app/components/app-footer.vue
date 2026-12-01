<script lang="ts" setup>
import type { NuxtLinkProps } from "#app";

const links = {
	imprint: { href: { path: "/imprint" }, label: "Impressum" },
} satisfies Record<string, { href: NuxtLinkProps["href"]; label: string }>;
</script>

<template>
	<footer class="border-t border-neutral-200 dark:border-neutral-700">
		<div class="container flex items-center justify-between gap-4 py-8">
			<nav aria-label="Sekundärnavigation">
				<ul class="flex items-center gap-4" role="list">
					<li v-for="(link, key) of links" :key="key">
						<NuxtLink :href="link.href">
							{{ link.label }}
						</NuxtLink>
					</li>
				</ul>
			</nav>

			<ColorSchemeSwitcher />
		</div>
	</footer>
</template>
