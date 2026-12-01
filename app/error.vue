<script lang="ts" setup>
const { error } = defineProps<{
	error:
		| Error
		| {
				url: string;
				statusCode: number;
				statusMessage: string;
				message: string;
				description: string;
		  };
}>();

const isNotFoundPage = computed(() => {
	return "statusCode" in error && error.statusCode === 404;
});

/** `error.vue` is _not_ wrapped in default layout out of the box. */
useHead({
	htmlAttrs: {
		lang: "de",
	},
	titleTemplate: "%s | ACDH App",
	title: computed(() => {
		return isNotFoundPage.value ? "Seite nicht gefunden" : "Fehler";
	}),
});

useSeoMeta({
	robots: {
		noindex: true,
	},
});

function onReset() {
	void clearError({ redirect: "/" });
}
</script>

<template>
	<MainContent class="grid min-h-full place-content-center place-items-center gap-y-3">
		<template v-if="isNotFoundPage">
			<PageTitle>Seite nicht gefunden</PageTitle>
		</template>

		<template v-else>
			<PageTitle>Etwas ist schief gelaufen!</PageTitle>
			<div class="flex items-center gap-4">
				<span>{{ "statusCode" in error ? error.statusCode : 500 }}</span>
				<span>{{ error.message }}</span>
			</div>
			<div>
				<button @click="onReset">Erneut versuchen</button>
			</div>
		</template>
	</MainContent>
</template>
