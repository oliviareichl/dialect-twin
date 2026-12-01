<script lang="ts" setup>
const colorMode = useColorMode();

const colorSchemes = [
	{ value: "system", label: "System" },
	{ value: "light", label: "Hell" },
	{ value: "dark", label: "Dunkel" },
] as const;
</script>

<template>
	<ClientOnly>
		<label>
			<span class="sr-only">Farbschema ändern</span>
			<select v-model="colorMode.preference">
				<option
					v-for="colorScheme of colorSchemes"
					:key="colorScheme.value"
					:value="colorScheme.value"
				>
					{{ colorScheme.label }}
				</option>
			</select>
		</label>
	</ClientOnly>
</template>
