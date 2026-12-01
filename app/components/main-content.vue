<script lang="ts" setup>
const id = "main-content";
</script>

<template>
	<main :id="id" class="w-full min-w-0 overflow-x-clip" :tabindex="-1">
		<slot />
	</main>
</template>
