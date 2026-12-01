<template>
	<NuxtErrorBoundary>
		<slot />

		<template #error="{ error }">
			<div class="relative">
				<Centered>
					<p>Fehler: {{ error }}</p>
				</Centered>
			</div>
		</template>
	</NuxtErrorBoundary>
</template>
