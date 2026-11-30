<script setup lang="ts">
const t = useTranslations();

usePageMetadata({
	title: t("IndexPage.meta.title"),
});

const visible = ref(false);

onMounted(() => {
	visible.value = true;
});
</script>

<template>
	<MainContent class="text-#252923 container py-4">
		<div class="absolute inset-0 z-0">
			<ClientOnly>
				<ModelViewer modelName="austria-map" />
			</ClientOnly>
		</div>

		<div
			class="absolute left-[4%] right-[4%] top-7 z-20 flex justify-between font-serif text-[11px] font-semibold tracking-[0.18em] sm:text-sm"
		>
			<span>DIALEKT / ÖSTERREICH</span>
			<span>EINE REISE DURCH SPRACHVARIANZ</span>
		</div>

		<div class="pointer-events-none absolute inset-0 z-20">
			<h1
				class="absolute transition-all duration-1000 ease-out left-[7%] top-[13%] font-['Cormorant_Garamond',serif] text-[clamp(3.5rem,8vw,8rem)] font-normal leading-[0.85] tracking-[-0.06em]"
				:class="visible ? 'translate-y-0' : '-translate-y-1/2'"
			>
				Finde deinen
			</h1>

			<div
				class="absolute left-1/2 top-[43%] w-full -translate-x-1/2 -translate-y-1/2 text-center font-['Bodoni_Moda',serif] text-[clamp(5.5rem,20vw,18rem)] font-extrabold leading-[0.8] tracking-[-0.095em] whitespace-nowrap"
			>
				DIALEKT
			</div>

			<h2
				class="absolute transition-all duration-1000 ease-out bottom-[20%] right-[7%] font-['Bodoni_Moda',serif] text-[clamp(4rem,11vw,10rem)] font-normal italic leading-[0.85] tracking-[-0.075em]"
				:class="visible ? 'translate-y-0' : 'translate-y-1/2'"
			>
				Zwilling.
			</h2>
		</div>

		<div class="absolute bottom-[20%] left-[7%] z-20 flex justify-between items-center pt-4">
			<NuxtLinkLocale
				href="/quiz"
				class="group border border-[#252923] px-8 py-4 font-serif text-xs font-semibold tracking-[0.2em] transition-all duration-300 hover:bg-[#252923] hover:text-[#E5E7E7] sm:text-sm"
			>
				<span class="flex items-center gap-5">
					JETZT STARTEN
					<span class="transition-transform duration-300 group-hover:translate-x-1"> → </span>
				</span>
			</NuxtLinkLocale>
		</div>
	</MainContent>
</template>
