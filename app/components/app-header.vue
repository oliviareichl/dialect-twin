<script lang="ts" setup>
import type { NuxtLinkProps } from "#app";

const links = {
	home: { href: { path: "/" }, label: "Startseite" },
} satisfies Record<string, { href: NuxtLinkProps["href"]; label: string }>;
</script>

<template>
	<header class="border-b border-neutral-200 dark:border-neutral-700">
		<div class="container flex items-center justify-between gap-4 py-8">
			<nav aria-label="Hauptnavigation">
				<ul class="flex items-center gap-4" role="list">
					<li v-for="(link, key) of links" :key="key">
						<NuxtLink :href="link.href">
							{{ link.label }}
						</NuxtLink>
					</li>
				</ul>
			</nav>
		</div>
	</header>
</template>
