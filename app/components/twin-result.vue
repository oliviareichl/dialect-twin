<script setup lang="ts">
import type Lenis from "lenis";

import AustriaPinMap, { type AustriaMapPin } from "@/components/austria-pin-map.vue";
import ResultTubesCanvas from "@/components/result-tubes-canvas.vue";
import { resolveTwinCoordinates } from "@/lib/austria-geo";
import type {
	AnswerComparisonItem,
	QuizResultResponse,
	RegionScoreItem,
	StopReason,
	TwinDTO,
	TwinGender,
} from "~/server/model/questionaire";

const AUSTRIAN_REGIONS = [
	"Burgenland",
	"Kärnten",
	"Niederösterreich",
	"Oberösterreich",
	"Salzburg",
	"Steiermark",
	"Tirol",
	"Vorarlberg",
	"Wien",
] as const;

const props = defineProps<{
	result: QuizResultResponse;
}>();

const emit = defineEmits<{
	restart: [];
}>();

const { $lenis } = useNuxtApp();

const primaryTwin = computed<TwinDTO | null>(() => {
	if (props.result.insufficientData) return null;
	return props.result.twins[0] ?? null;
});

const runnerUpTwins = computed<TwinDTO[]>(() => {
	if (props.result.insufficientData) return [];
	return props.result.twins.slice(1);
});

const leadingRegion = computed(() => props.result.regions[0] ?? null);

const hasDistinctOrt = computed(() => {
	const twin = primaryTwin.value;
	return Boolean(twin?.ort && twin.ort !== twin.bundesland);
});

const hasPrimaryDemographics = computed(() => {
	const twin = primaryTwin.value;
	if (!twin) return false;
	return Boolean(twin.gender || twin.isStudent !== null || twin.jobDescription);
});

const hoveredNeighborId = ref<string | null>(null);
const selectedNeighborId = ref<string | null>(null);

const primaryLocation = computed(() =>
	primaryTwin.value ? resolveTwinCoordinates(primaryTwin.value) : null,
);

const focusedNeighborId = computed(() => hoveredNeighborId.value ?? selectedNeighborId.value);

const neighborMapPins = computed<AustriaMapPin[]>(() => {
	const pins: AustriaMapPin[] = [];
	runnerUpTwins.value.forEach((twin, idx) => {
		const loc = resolveTwinCoordinates(twin);
		if (!loc) return;
		pins.push({
			id: twin.anonCode,
			lat: loc.lat,
			lng: loc.lng,
			plz: twin.plz,
			label: twin.ort ?? twin.bundesland,
			sublabel: twin.bundesland,
			badge: `0${idx + 2}`,
			isApproximate: loc.isApproximate,
		});
	});
	return pins;
});

function toggleSelectedNeighbor(id: string) {
	selectedNeighborId.value = selectedNeighborId.value === id ? null : id;
}

const stopReasonLabel = computed(() => {
	const map: Record<StopReason, string> = {
		max_steps: "Alle 10 Fragen beantwortet",
		no_more_questions: "Alle verfügbaren Fragen beantwortet",
		low_marginal_ig: "Frühzeitig konvergiert (geringer weiterer Informationsgewinn)",
		twin_converged: "Eindeutiger Dialekt-Zwilling gefunden",
		region_converged: "Region eindeutig eingegrenzt",
		insufficient_signal: "Zu wenige eindeutige Dialekt-Antworten erkannt",
	};
	return map[props.result.stopReason];
});

const signatureWords = computed(() => primaryTwin.value?.signatureWords ?? []);
const answerComparisons = computed<AnswerComparisonItem[]>(() => props.result.answerComparison);

const regionBars = computed<RegionScoreItem[]>(() => {
	const byRegion = new Map<string, RegionScoreItem>();
	for (const item of props.result.regions) {
		byRegion.set(item.bundesland, item);
	}
	for (const region of AUSTRIAN_REGIONS) {
		if (!byRegion.has(region)) {
			byRegion.set(region, { bundesland: region, probability: 0, lift: 0 });
		}
	}
	return Array.from(byRegion.values()).sort(
		(a, b) => b.probability - a.probability || a.bundesland.localeCompare(b.bundesland, "de"),
	);
});

const comparisonCardWidthClass = computed(() => {
	const count = answerComparisons.value.length;
	if (count <= 2) return "w-full sm:w-[calc((100%-1rem)/2)]";
	return "w-full sm:w-[calc((100%-1rem)/2)] lg:w-[calc((100%-2rem)/3)]";
});

const maxLift = computed(() => {
	const lifts = signatureWords.value.map((item) => item.lift);
	return Math.max(...lifts, 1);
});

function formatPercent(val: number): string {
	const pct = val * 100;
	if (pct === 0) return "0%";
	if (pct >= 10) return `${Math.round(pct)}%`;
	if (pct >= 1) return `${pct.toFixed(1)}%`;
	return `${pct.toFixed(2)}%`;
}

function formatDatasetPercent(pct: number): string {
	if (pct >= 10) return `${Math.round(pct)}%`;
	if (pct >= 1) return `${pct.toFixed(1)}%`;
	return `${pct.toFixed(2)}%`;
}

function formatLift(val: number): string {
	return `${val.toFixed(1)}×`;
}

function formatVariableLabel(variable: string): string {
	return variable.replaceAll("/", " · ");
}

function formatGender(gender: TwinGender | null): string | null {
	if (!gender) return null;
	if (gender === "weiblich") return "Weiblich";
	if (gender === "männlich") return "Männlich";
	return "Divers";
}

function formatSpeakerPhrase(twin: TwinDTO): string {
	if (twin.gender === "weiblich") return "einer Sprecherin";
	if (twin.gender === "männlich") return "einem Sprecher";
	return "einer Person";
}

function formatStudentStatus(twin: TwinDTO): string | null {
	if (twin.isStudent === null) return null;
	if (twin.isStudent) {
		if (twin.gender === "weiblich") return "Studentin";
		if (twin.gender === "männlich") return "Student";
		return "Studierend";
	}
	return "Nicht studierend";
}

function formatOccupationHeading(isStudent: boolean | null): string {
	if (isStudent === true) return "STUDIUM";
	if (isStudent === false) return "BERUF / TÄTIGKEIT";
	return "BERUF / STUDIUM";
}

function formatOccupationLabel(isStudent: boolean | null): string {
	if (isStudent === true) return "Studium";
	if (isStudent === false) return "Beruf / Tätigkeit";
	return "Beruf / Studium";
}

function clamp01(value: number): number {
	return Math.min(1, Math.max(0, value));
}

// Intro choreography state
const phase = ref<"intro" | "ready">("intro");
const introEntered = ref(false);
const introExiting = ref(false);
const overviewEntered = ref(false);
const displayedProbability = ref(0);

// Lenis scrollytelling state
const rootRef = ref<HTMLElement | null>(null);
const introRef = ref<HTMLElement | null>(null);
const fallbackRef = ref<HTMLElement | null>(null);
const chapterNavRef = ref<HTMLElement | null>(null);
const overviewRef = ref<HTMLElement | null>(null);
const originRef = ref<HTMLElement | null>(null);
const comparisonRef = ref<HTMLElement | null>(null);
const regionsRef = ref<HTMLElement | null>(null);
const wordsRunwayRef = ref<HTMLElement | null>(null);
const runnersRef = ref<HTMLElement | null>(null);
const finaleRef = ref<HTMLElement | null>(null);

const scrollProgress = ref(0);
const scrollVelocity = ref(0);
const activeChapter = ref(0);

const originProgress = ref(0);
const comparisonProgress = ref(0);
const regionsProgress = ref(0);
const wordsProgress = ref(0);
const runnersProgress = ref(0);
const finaleProgress = ref(0);

const chapters = computed(() => {
	const raw: Array<{ id: string; label: string }> = [
		{ id: "overview", label: "Überblick" },
		{ id: "origin", label: "Herkunft" },
	];
	if (answerComparisons.value.length > 0) {
		raw.push({ id: "comparison", label: "Wortvergleich" });
	}
	if (signatureWords.value.length > 0) {
		raw.push({ id: "words", label: "Schlüsselwörter" });
	}
	if (runnerUpTwins.value.length > 0) {
		raw.push({ id: "runners", label: "Verwandte" });
	}
	if (regionBars.value.length > 0) {
		raw.push({ id: "regions", label: "Regionen" });
	}
	raw.push({ id: "finale", label: "Fazit" });
	return raw.map((item, idx) => ({
		...item,
		code: String(idx).padStart(2, "0"),
	}));
});

function getChapterCode(id: string): string {
	return chapters.value.find((chapter) => chapter.id === id)?.code ?? "00";
}

function getChapterElement(id: string): HTMLElement | null {
	switch (id) {
		case "overview":
			return overviewRef.value;
		case "origin":
			return originRef.value;
		case "comparison":
			return comparisonRef.value;
		case "regions":
			return regionsRef.value;
		case "words":
			return wordsRunwayRef.value;
		case "runners":
			return runnersRef.value;
		case "finale":
			return finaleRef.value;
		default:
			return null;
	}
}

const activeWordIndex = computed(() => {
	const count = signatureWords.value.length;
	if (count <= 1) return 0;
	return Math.min(count - 1, Math.floor(wordsProgress.value * count));
});

const activeWord = computed(() => signatureWords.value[activeWordIndex.value] ?? null);

const wordsRunwayHeightStyle = computed(() => {
	const count = Math.max(signatureWords.value.length, 1);
	return { height: `${count * 95 + 20}svh` };
});

const timers: number[] = [];
let countUpRafId = 0;
let unsubscribeLenis: (() => void) | null = null;

function clearScheduledTimers() {
	while (timers.length > 0) {
		const id = timers.pop();
		if (id !== undefined) {
			window.clearTimeout(id);
		}
	}
	if (countUpRafId) {
		cancelAnimationFrame(countUpRafId);
		countUpRafId = 0;
	}
}

function animateProbabilityCountUp() {
	const target = (primaryTwin.value?.matchScore ?? 0) * 100;
	const duration = 1100;
	const start = performance.now();

	function step(now: number) {
		const elapsed = clamp01((now - start) / duration);
		const eased = 1 - Math.pow(1 - elapsed, 3);
		displayedProbability.value = target * eased;
		if (elapsed < 1) {
			countUpRafId = requestAnimationFrame(step);
		} else {
			displayedProbability.value = target;
			countUpRafId = 0;
		}
	}

	countUpRafId = requestAnimationFrame(step);
}

function getSectionRevealProgress(element: HTMLElement | null): number {
	if (!element) return 0;
	const rect = element.getBoundingClientRect();
	const vh = window.innerHeight || 1;
	// 0 as the top enters the bottom of the viewport, 1 once centered/settled
	return clamp01((vh * 0.92 - rect.top) / (vh * 0.65));
}

function updateScrollMetrics(velocity = 0) {
	scrollVelocity.value = velocity;

	if (!rootRef.value || phase.value !== "ready") return;

	const vh = window.innerHeight || 1;
	const rootRect = rootRef.value.getBoundingClientRect();
	const totalScrollable = Math.max(rootRect.height - vh, 1);
	scrollProgress.value = clamp01(-rootRect.top / totalScrollable);

	originProgress.value = getSectionRevealProgress(originRef.value);
	comparisonProgress.value = getSectionRevealProgress(comparisonRef.value);
	regionsProgress.value = getSectionRevealProgress(regionsRef.value);
	runnersProgress.value = getSectionRevealProgress(runnersRef.value);
	finaleProgress.value = getSectionRevealProgress(finaleRef.value);

	if (wordsRunwayRef.value) {
		const runwayRect = wordsRunwayRef.value.getBoundingClientRect();
		const runwayScrollable = Math.max(runwayRect.height - vh, 1);
		wordsProgress.value = clamp01(-runwayRect.top / runwayScrollable);
	}

	const probeY = vh * 0.42;
	let current = 0;
	for (let i = 0; i < chapters.value.length; i++) {
		const el = getChapterElement(chapters.value[i]!.id);
		if (el && el.getBoundingClientRect().top <= probeY) {
			current = i;
		}
	}
	activeChapter.value = current;
}

function handleLenisScroll(lenis: Lenis) {
	updateScrollMetrics(lenis.velocity);
}

function finishIntro() {
	if (phase.value === "ready") return;
	clearScheduledTimers();
	introExiting.value = true;

	const revealTimer = window.setTimeout(async () => {
		phase.value = "ready";
		await nextTick();
		$lenis?.resize();
		$lenis?.start();
		updateScrollMetrics(0);

		const settleTimer = window.setTimeout(() => {
			overviewEntered.value = true;
			animateProbabilityCountUp();
		}, 60);
		timers.push(settleTimer);
	}, 620);

	timers.push(revealTimer);
}

function startIntroSequence() {
	clearScheduledTimers();
	phase.value = "intro";
	introEntered.value = false;
	introExiting.value = false;
	overviewEntered.value = false;
	displayedProbability.value = 0;
	scrollProgress.value = 0;
	activeChapter.value = 0;

	$lenis?.stop();

	const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
	const enterTimer = window.setTimeout(() => {
		introEntered.value = true;
	}, 80);
	timers.push(enterTimer);

	const holdDuration = reducedMotion ? 1100 : 2900;
	const exitTimer = window.setTimeout(() => {
		finishIntro();
	}, holdDuration);
	timers.push(exitTimer);
}

const FOCUSABLE_SELECTOR =
	'button:not([disabled]):not([tabindex="-1"]), a[href]:not([tabindex="-1"]), input:not([disabled]):not([tabindex="-1"]), select:not([disabled]):not([tabindex="-1"]), textarea:not([disabled]):not([tabindex="-1"]), [tabindex]:not([tabindex="-1"])';

function getFocusableElements(container: HTMLElement | null): Array<HTMLElement> {
	if (!container) return [];
	return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter((el) => {
		if (el.closest("[inert]")) return false;
		const style = window.getComputedStyle(el);
		if (style.display === "none" || style.visibility === "hidden") return false;
		return el.getClientRects().length > 0;
	});
}

function getCurrentScrollContextElement(): HTMLElement | null {
	if (phase.value === "intro") return introRef.value;
	if (!primaryTwin.value) return fallbackRef.value;

	const vh = window.innerHeight || 1;
	const probeY = vh * 0.45;
	let currentEl: HTMLElement | null = overviewRef.value;

	for (const chapter of chapters.value) {
		const el = getChapterElement(chapter.id);
		if (!el) continue;
		if (el.getBoundingClientRect().top <= probeY) {
			currentEl = el;
		}
	}

	return currentEl;
}

function onResultKeyDown(event: KeyboardEvent) {
	if (event.key !== "Tab" || event.ctrlKey || event.metaKey || event.altKey) {
		return;
	}

	event.preventDefault();

	const activeEl = document.activeElement instanceof HTMLElement ? document.activeElement : null;
	const contextEl =
		activeEl && chapterNavRef.value?.contains(activeEl)
			? chapterNavRef.value
			: getCurrentScrollContextElement();

	const controls = getFocusableElements(contextEl);
	if (controls.length === 0) return;

	const currentIndex = activeEl ? controls.indexOf(activeEl) : -1;
	const nextIndex =
		currentIndex === -1
			? event.shiftKey
				? controls.length - 1
				: 0
			: event.shiftKey
				? (currentIndex - 1 + controls.length) % controls.length
				: (currentIndex + 1) % controls.length;

	controls[nextIndex]?.focus({ preventScroll: true });
}

function blurActiveElement() {
	if (document.activeElement instanceof HTMLElement) {
		document.activeElement.blur();
	}
}

function replayIntro() {
	blurActiveElement();
	if (rootRef.value) {
		$lenis?.scrollTo(rootRef.value, {
			duration: 0.9,
			force: true,
			onComplete: () => {
				startIntroSequence();
			},
		});
	} else {
		startIntroSequence();
	}
}

function scrollToChapter(index: number) {
	const chapter = chapters.value[index];
	if (!chapter) return;
	const target = getChapterElement(chapter.id);
	if (!target) return;
	blurActiveElement();
	$lenis?.start();
	$lenis?.scrollTo(target, { duration: 1.25, force: true });
}

function scrollToWord(index: number) {
	if (!wordsRunwayRef.value) return;
	const count = Math.max(signatureWords.value.length, 1);
	const runwayTop = wordsRunwayRef.value.getBoundingClientRect().top + window.scrollY;
	const runwayScrollable = Math.max(wordsRunwayRef.value.offsetHeight - window.innerHeight, 1);
	const fraction = (index + 0.35) / count;
	$lenis?.start();
	$lenis?.scrollTo(runwayTop + runwayScrollable * clamp01(fraction), {
		duration: 1.0,
		force: true,
	});
}

function onWindowResize() {
	$lenis?.resize();
	updateScrollMetrics(0);
}

onMounted(() => {
	if ($lenis) {
		unsubscribeLenis = $lenis.on("scroll", handleLenisScroll);
	}
	window.addEventListener("resize", onWindowResize);
	window.addEventListener("keydown", onResultKeyDown);
	startIntroSequence();
});

watch(
	() => props.result,
	() => {
		hoveredNeighborId.value = null;
		selectedNeighborId.value = null;
		startIntroSequence();
	},
);

onBeforeUnmount(() => {
	clearScheduledTimers();
	unsubscribeLenis?.();
	unsubscribeLenis = null;
	window.removeEventListener("resize", onWindowResize);
	window.removeEventListener("keydown", onResultKeyDown);
});
</script>

<template>
	<div ref="rootRef" class="relative w-full overflow-x-clip bg-[#E5E7E7] text-[#252923]">
		<!-- Sticky Full-Viewport Three.js Tubes Background -->
		<div class="pointer-events-none sticky top-0 z-0 h-svh w-full overflow-hidden">
			<ClientOnly>
				<ResultTubesCanvas
					:phase="phase"
					:scroll-progress="scrollProgress"
					:scroll-velocity="scrollVelocity"
				/>
			</ClientOnly>
		</div>

		<!-- Foreground Content Layer -->
		<div class="relative z-10 -mt-[100svh] w-full min-w-0">
			<!-- ACT 1: Dramatic Centered Intro Reveal ("Und dein Dialekt Zwilling ist....") -->
			<section
				v-if="phase === 'intro'"
				ref="introRef"
				class="relative flex h-svh w-full flex-col items-center justify-center overflow-hidden px-5 text-center sm:px-6"
			>
				<div
					class="absolute left-[4%] right-[4%] top-6 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 font-serif text-[10px] font-semibold tracking-[0.14em] transition-opacity duration-700 sm:top-7 sm:text-sm sm:tracking-[0.18em]"
					:class="introEntered && !introExiting ? 'opacity-100' : 'opacity-0'"
				>
					<span>DIALEKT / ANALYSE</span>
					<span>AUSWERTUNG ABGESCHLOSSEN</span>
				</div>

				<div
					class="mx-auto w-full max-w-5xl transition-all duration-700 ease-out"
					:class="
						introExiting
							? '-translate-y-8 scale-95 opacity-0'
							: introEntered
								? 'translate-y-0 scale-100 opacity-100'
								: 'translate-y-8 scale-[0.98] opacity-0'
					"
				>
					<p
						class="mb-4 font-serif text-[11px] font-semibold uppercase tracking-[0.22em] text-[#252923]/65 sm:text-xs sm:tracking-[0.26em]"
					>
						SPRACHPROFIL ABGEGLICHEN
					</p>

					<h1
						class="font-['Cormorant_Garamond',serif] text-[clamp(2rem,6vw,5.4rem)] font-normal leading-[0.95] tracking-[-0.04em] sm:text-[clamp(2.4rem,6vw,5.4rem)]"
					>
						Und dein
					</h1>

					<div
						class="mt-1 font-['Bodoni_Moda',serif] text-[clamp(2.3rem,10vw,9.5rem)] font-extrabold leading-[0.86] tracking-[-0.065em] wrap-break-word sm:text-[clamp(3.2rem,11vw,9.5rem)] sm:tracking-[-0.075em]"
					>
						Dialekt Zwilling
					</div>

					<div
						class="mt-3 flex items-baseline justify-center gap-1 font-['Bodoni_Moda',serif] text-[clamp(2.1rem,7vw,6.2rem)] font-normal italic leading-[0.9] tracking-[-0.05em] sm:text-[clamp(2.6rem,7vw,6.2rem)]"
					>
						<span>ist</span>
						<span class="inline-flex text-[#8470ff]" aria-label="....">
							<span class="intro-dot intro-dot-1">.</span>
							<span class="intro-dot intro-dot-2">.</span>
							<span class="intro-dot intro-dot-3">.</span>
							<span class="intro-dot intro-dot-4">.</span>
						</span>
					</div>

					<!-- Hairline Reveal Progress Sweep -->
					<div class="mx-auto mt-10 h-px w-44 max-w-full overflow-hidden bg-[#252923]/20 sm:w-64">
						<div class="intro-progress-bar h-full bg-[#8470ff]" />
					</div>
				</div>

				<button
					type="button"
					class="absolute bottom-8 right-[5%] border border-[#252923]/40 bg-[#E5E7E7]/65 px-4 py-2 font-serif text-[10px] font-semibold tracking-[0.2em] backdrop-blur-sm transition-all hover:border-[#252923] hover:bg-[#252923] hover:text-[#E5E7E7] focus-visible:border-[#8470ff] focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#8470ff]/60 sm:text-xs"
					@click="finishIntro"
				>
					ÜBERSPRINGEN →
				</button>
			</section>

			<!-- ACT 2 & ACT 3: Twin Overview + Lenis Scrollytelling -->
			<template v-else-if="primaryTwin">
				<!-- Sticky Side Chapter Navigation (Desktop) -->
				<nav
					ref="chapterNavRef"
					aria-label="Fakten-Kapitel"
					class="pointer-events-auto fixed right-5 top-1/2 z-30 hidden -translate-y-1/2 flex-col items-end gap-3 lg:flex"
				>
					<button
						v-for="(chapter, index) in chapters"
						:key="chapter.id"
						type="button"
						class="group flex items-center gap-2.5 font-serif text-[10px] tracking-[0.2em] transition-all duration-300"
						:class="
							activeChapter === index
								? 'font-semibold text-[#252923]'
								: 'text-[#252923]/45 hover:text-[#252923]'
						"
						@click="scrollToChapter(index)"
					>
						<span
							class="uppercase transition-opacity duration-300"
							:class="activeChapter === index ? 'opacity-100' : 'opacity-0 group-hover:opacity-100'"
						>
							{{ chapter.label }}
						</span>
						<span class="tabular-nums">{{ chapter.code }}</span>
						<span
							class="block h-px transition-all duration-300"
							:class="
								activeChapter === index
									? 'w-7 bg-[#8470ff]'
									: 'w-3 bg-[#252923]/35 group-hover:w-5 group-hover:bg-[#252923]'
							"
						/>
					</button>
				</nav>

				<!-- ACT 2: TWIN OVERVIEW HERO -->
				<section
					ref="overviewRef"
					class="relative flex min-h-svh w-full flex-col justify-between px-4 py-6 sm:px-10 sm:py-7 lg:pr-24"
				>
					<header
						class="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 font-serif text-[10px] font-semibold tracking-[0.14em] transition-all duration-700 sm:text-sm sm:tracking-[0.18em]"
						:class="overviewEntered ? 'translate-y-0 opacity-100' : '-translate-y-3 opacity-0'"
					>
						<span>DIALEKT-ZWILLING / ÜBERBLICK</span>
						<span class="min-w-0 text-[#252923]/70 break-all sm:break-normal">
							PROFIL {{ primaryTwin.anonCode }}
						</span>
					</header>

					<div
						class="mx-auto my-auto flex w-full min-w-0 max-w-6xl flex-col items-center py-8 text-center transition-all duration-1000 ease-out sm:py-10"
						:class="overviewEntered ? 'translate-y-0 opacity-100' : 'translate-y-10 opacity-0'"
					>
						<p
							class="font-serif text-[10px] font-semibold uppercase tracking-[0.2em] text-[#252923]/70 sm:text-xs sm:tracking-[0.24em]"
						>
							DEIN DIALEKT-ZWILLING KOMMT AUS
						</p>

						<h1
							class="mt-2 w-full max-w-full font-['Bodoni_Moda',serif] text-[clamp(2.2rem,10.5vw,11rem)] font-extrabold leading-[0.88] tracking-[-0.06em] wrap-break-word hyphens-auto sm:text-[clamp(3.8rem,13vw,11rem)] sm:leading-[0.85] sm:tracking-[-0.075em]"
						>
							{{ primaryTwin.ort ?? primaryTwin.bundesland }}
						</h1>

						<p
							class="mt-2 w-full max-w-full font-['Cormorant_Garamond',serif] text-[clamp(1.45rem,5.5vw,4.4rem)] font-normal italic leading-[0.98] tracking-[-0.03em] text-[#252923]/85 wrap-break-word sm:text-[clamp(2rem,5vw,4.4rem)] sm:leading-[0.95]"
						>
							<template v-if="hasDistinctOrt">{{ primaryTwin.bundesland }}</template>
							<span
								v-if="hasDistinctOrt && primaryTwin.dialectName"
								class="not-italic text-[#8470ff]"
							>
								·
							</span>
							<span v-if="primaryTwin.dialectName">{{ primaryTwin.dialectName }}</span>
							<span v-else-if="!hasDistinctOrt">Österreichischer Dialekt</span>
						</p>

						<!-- Key Twin Facts Overview Strip -->
						<div
							class="mt-8 grid w-full max-w-5xl grid-cols-2 gap-2.5 sm:mt-12 sm:gap-3 md:grid-cols-4"
						>
							<div
								class="min-w-0 border border-[#252923]/20 bg-[#E5E7E7]/72 p-3.5 text-left backdrop-blur-md sm:p-5"
							>
								<p
									class="font-serif text-[9px] font-semibold tracking-[0.12em] text-[#252923]/65 wrap-break-word sm:text-[10px] sm:tracking-[0.2em]"
								>
									ÜBEREINSTIMMUNG
								</p>
								<p
									class="mt-2 font-['Bodoni_Moda',serif] text-2xl font-bold leading-none tracking-[-0.04em] tabular-nums sm:text-4xl"
								>
									{{ formatPercent(displayedProbability / 100) }}
								</p>
								<div class="mt-3 h-1 w-full overflow-hidden bg-[#252923]/15">
									<div
										class="h-full bg-[#8470ff] transition-all duration-300"
										:style="{ width: `${Math.min(100, displayedProbability)}%` }"
									/>
								</div>
							</div>

							<div
								class="min-w-0 border border-[#252923]/20 bg-[#E5E7E7]/72 p-3.5 text-left backdrop-blur-md sm:p-5"
							>
								<p
									class="font-serif text-[9px] font-semibold tracking-[0.12em] text-[#252923]/65 sm:text-[10px] sm:tracking-[0.2em]"
								>
									DIALEKT
								</p>
								<p
									class="mt-2 font-['Cormorant_Garamond',serif] text-xl font-semibold leading-tight wrap-break-word hyphens-auto sm:text-3xl"
								>
									{{ primaryTwin.dialectName ?? "Dialekt" }}
								</p>
								<p class="mt-1.5 font-serif text-[11px] text-[#252923]/65 wrap-break-word">
									{{ primaryTwin.bundesland }}
								</p>
							</div>

							<div
								class="min-w-0 border border-[#252923]/20 bg-[#E5E7E7]/72 p-3.5 text-left backdrop-blur-md sm:p-5"
							>
								<p
									class="font-serif text-[9px] font-semibold tracking-[0.12em] text-[#252923]/65 sm:text-[10px] sm:tracking-[0.2em]"
								>
									GENERATION
								</p>
								<p
									class="mt-2 font-['Bodoni_Moda',serif] text-2xl font-bold leading-none tracking-[-0.04em] wrap-break-word sm:text-4xl"
								>
									{{ primaryTwin.birthDecade ?? "—" }}
								</p>
								<p class="mt-1.5 font-serif text-[11px] text-[#252923]/65 wrap-break-word">
									{{ primaryTwin.answeredCount }} Antworten im Korpus
								</p>
							</div>

							<div
								class="min-w-0 border border-[#252923]/20 bg-[#E5E7E7]/72 p-3.5 text-left backdrop-blur-md sm:p-5"
							>
								<p
									class="font-serif text-[9px] font-semibold tracking-[0.12em] text-[#252923]/65 sm:text-[10px] sm:tracking-[0.2em]"
								>
									GEMEINSAM
								</p>
								<p
									class="mt-2 font-['Bodoni_Moda',serif] text-2xl font-bold leading-none tracking-[-0.04em] tabular-nums sm:text-4xl"
								>
									{{ primaryTwin.sharedAnswersCount }} / {{ primaryTwin.comparableAnswersCount }}
								</p>
								<p class="mt-1.5 font-serif text-[11px] text-[#252923]/65 wrap-break-word">
									{{ signatureWords.length }} typische Schlüsselwörter
								</p>
							</div>
						</div>

						<!-- Demographic Twin Overview Strip (Gender | Student Status & Study/Job) -->
						<div
							v-if="hasPrimaryDemographics"
							class="mt-2.5 grid w-full max-w-5xl grid-cols-1 gap-2.5 sm:mt-3 sm:grid-cols-12 sm:gap-3"
						>
							<div
								class="min-w-0 border border-[#252923]/20 bg-[#E5E7E7]/72 p-3.5 text-left backdrop-blur-md sm:col-span-4 sm:p-5"
							>
								<p
									class="font-serif text-[9px] font-semibold tracking-[0.12em] text-[#252923]/65 sm:text-[10px] sm:tracking-[0.2em]"
								>
									GESCHLECHT
								</p>
								<p
									class="mt-2 font-['Cormorant_Garamond',serif] text-xl font-semibold leading-tight wrap-break-word sm:text-3xl"
								>
									{{ formatGender(primaryTwin.gender) ?? "—" }}
								</p>
							</div>

							<div
								class="min-w-0 border border-[#252923]/20 bg-[#E5E7E7]/72 p-3.5 text-left backdrop-blur-md sm:col-span-8 sm:p-5"
							>
								<div class="flex flex-wrap items-center justify-between gap-2">
									<p
										class="font-serif text-[9px] font-semibold tracking-[0.12em] text-[#252923]/65 sm:text-[10px] sm:tracking-[0.2em]"
									>
										{{ formatOccupationHeading(primaryTwin.isStudent) }}
									</p>
									<span
										v-if="primaryTwin.isStudent !== null"
										class="border px-2 py-0.5 font-serif text-[9px] font-semibold uppercase tracking-[0.14em]"
										:class="
											primaryTwin.isStudent
												? 'border-[#8470ff]/50 bg-[#8470ff]/12 text-[#8470ff]'
												: 'border-[#252923]/25 bg-[#252923]/5 text-[#252923]/70'
										"
									>
										{{ formatStudentStatus(primaryTwin) }}
									</span>
								</div>
								<p
									class="mt-2 font-['Cormorant_Garamond',serif] text-xl font-semibold leading-snug wrap-break-word hyphens-auto sm:text-2xl"
									:class="
										primaryTwin.jobDescription ? 'text-[#252923]' : 'italic text-[#252923]/45'
									"
								>
									{{ primaryTwin.jobDescription ?? "Keine Angabe" }}
								</p>
							</div>
						</div>

						<!-- 3D Austria GLB Map with Pulsing Three.js Waveform Pin -->
						<div v-if="primaryLocation" class="mt-4 w-full min-w-0 max-w-5xl">
							<ClientOnly>
								<AustriaPinMap
									:lat="primaryLocation.lat"
									:lng="primaryLocation.lng"
									:plz="primaryTwin.plz"
									:label="primaryTwin.ort ?? primaryTwin.bundesland"
									:sublabel="hasDistinctOrt ? primaryTwin.bundesland : undefined"
									:is-approximate="primaryLocation.isApproximate"
								/>
							</ClientOnly>
						</div>
					</div>

					<!-- Scroll Cue into Lenis Scrollytelling -->
					<div
						class="flex flex-col items-center gap-3 pb-2 transition-all duration-1000 delay-300"
						:class="overviewEntered ? 'translate-y-0 opacity-100' : 'translate-y-4 opacity-0'"
					>
						<button
							type="button"
							class="group flex flex-col items-center gap-2 font-serif text-[11px] font-semibold tracking-[0.22em] text-[#252923]/80 transition-colors hover:text-[#252923] focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#8470ff] focus-visible:ring-offset-4 focus-visible:ring-offset-[#E5E7E7]"
							@click="scrollToChapter(1)"
						>
							<span>SCROLLE FÜR ALLE FAKTEN</span>
							<span class="scroll-cue-arrow text-base text-[#8470ff]">↓</span>
						</button>
					</div>
				</section>

				<!-- ACT 3 — CHAPTER 01: HERKUNFT & PROFIL -->
				<section
					ref="originRef"
					class="relative flex min-h-svh w-full items-center px-4 py-16 sm:px-10 sm:py-20 lg:pr-28"
				>
					<div
						class="mx-auto grid w-full min-w-0 max-w-6xl gap-8 sm:gap-10 md:grid-cols-12 md:items-end"
						:style="{
							opacity: 0.2 + originProgress * 0.8,
							transform: `translate3d(0, ${(1 - originProgress) * 44}px, 0)`,
						}"
					>
						<div class="min-w-0 md:col-span-7">
							<p class="font-serif text-xs font-semibold tracking-[0.22em] text-[#8470ff]">
								01 / HERKUNFT & PROFIL
							</p>
							<h2
								class="mt-4 font-['Cormorant_Garamond',serif] text-[clamp(2.1rem,8.5vw,6.2rem)] font-normal leading-[0.9] tracking-[-0.045em] wrap-break-word hyphens-auto sm:text-[clamp(2.8rem,7vw,6.2rem)]"
							>
								Zuhause in
								<span class="font-['Bodoni_Moda',serif] font-bold italic">
									{{ primaryTwin.ort ?? primaryTwin.bundesland }}
								</span>
							</h2>
							<p
								class="mt-6 max-w-xl font-['Cormorant_Garamond',serif] text-xl leading-relaxed text-[#252923]/85 wrap-break-word sm:text-3xl"
							>
								Deine Antworten passen am stärksten zu {{ formatSpeakerPhrase(primaryTwin) }} aus
								<strong>{{ primaryTwin.ort ?? primaryTwin.bundesland }}</strong>
								<template v-if="hasDistinctOrt"> ({{ primaryTwin.bundesland }})</template>
								<template v-if="primaryTwin.birthDecade">
									aus den <strong>{{ primaryTwin.birthDecade }}</strong> Jahren
								</template>
								<template v-if="primaryTwin.dialectName">
									mit der Selbstbezeichnung <em>„{{ primaryTwin.dialectName }}“</em>
								</template>
								.
								<template v-if="primaryTwin.isStudent === true && primaryTwin.jobDescription">
									Dein Zwilling studiert <strong>{{ primaryTwin.jobDescription }}</strong>.
								</template>
								<template v-else-if="primaryTwin.isStudent === true">
									Dein Zwilling studiert derzeit.
								</template>
								<template v-else-if="primaryTwin.jobDescription">
									{{ formatOccupationLabel(primaryTwin.isStudent) }}:
									<strong>{{ primaryTwin.jobDescription }}</strong>.
								</template>
							</p>
						</div>

						<div class="min-w-0 md:col-span-5">
							<div class="border border-[#252923]/25 bg-[#E5E7E7]/76 p-5 backdrop-blur-md sm:p-8">
								<p class="font-serif text-[10px] font-semibold tracking-[0.22em] text-[#252923]/60">
									STECKBRIEF DES ZWILLINGS
								</p>
								<dl class="mt-5 divide-y divide-[#252923]/15 font-serif text-sm">
									<div class="flex justify-between gap-4 py-3">
										<dt class="shrink-0 text-[#252923]/65">Ort</dt>
										<dd class="min-w-0 text-right font-semibold wrap-break-word">
											{{ primaryTwin.ort ?? "—" }}
										</dd>
									</div>
									<div v-if="primaryTwin.plz" class="flex justify-between gap-4 py-3">
										<dt class="shrink-0 text-[#252923]/65">Postleitzahl</dt>
										<dd class="min-w-0 text-right font-mono text-xs font-semibold tabular-nums">
											{{ primaryTwin.plz }}
										</dd>
									</div>
									<div class="flex justify-between gap-4 py-3">
										<dt class="shrink-0 text-[#252923]/65">Bundesland</dt>
										<dd class="min-w-0 text-right font-semibold wrap-break-word">
											{{ primaryTwin.bundesland }}
										</dd>
									</div>
									<div class="flex justify-between gap-4 py-3">
										<dt class="shrink-0 text-[#252923]/65">Dialekt</dt>
										<dd class="min-w-0 text-right font-semibold wrap-break-word">
											{{ primaryTwin.dialectName ?? "—" }}
										</dd>
									</div>
									<div class="flex justify-between gap-4 py-3">
										<dt class="shrink-0 text-[#252923]/65">Geburtsjahrzehnt</dt>
										<dd class="min-w-0 text-right font-semibold wrap-break-word">
											{{ primaryTwin.birthDecade ?? "—" }}
										</dd>
									</div>
									<div v-if="primaryTwin.gender" class="flex justify-between gap-4 py-3">
										<dt class="shrink-0 text-[#252923]/65">Geschlecht</dt>
										<dd class="min-w-0 text-right font-semibold wrap-break-word">
											{{ formatGender(primaryTwin.gender) }}
										</dd>
									</div>
									<div
										v-if="primaryTwin.isStudent !== null"
										class="flex justify-between gap-4 py-3"
									>
										<dt class="shrink-0 text-[#252923]/65">Studierend</dt>
										<dd class="min-w-0 text-right font-semibold wrap-break-word">
											{{ primaryTwin.isStudent ? "Ja" : "Nein" }}
										</dd>
									</div>
									<div v-if="primaryTwin.jobDescription" class="flex justify-between gap-4 py-3">
										<dt class="shrink-0 text-[#252923]/65">
											{{ formatOccupationLabel(primaryTwin.isStudent) }}
										</dt>
										<dd class="min-w-0 text-right font-semibold wrap-break-word hyphens-auto">
											{{ primaryTwin.jobDescription }}
										</dd>
									</div>
									<div class="flex justify-between gap-4 py-3">
										<dt class="shrink-0 text-[#252923]/65">Antworten im Datensatz</dt>
										<dd class="min-w-0 text-right font-semibold">
											{{ primaryTwin.answeredCount }} Fragen
										</dd>
									</div>
								</dl>
							</div>
						</div>
					</div>
				</section>

				<!-- ACT 3 — CHAPTER 02: WORTVERGLEICH (ALL WORD CARDS IN ONE VIEW) -->
				<section
					v-if="answerComparisons.length > 0"
					ref="comparisonRef"
					class="relative flex min-h-svh w-full items-center px-4 py-16 sm:px-10 lg:pr-28"
				>
					<div
						class="mx-auto w-full min-w-0 max-w-6xl"
						:style="{
							opacity: 0.2 + comparisonProgress * 0.8,
							transform: `translate3d(0, ${(1 - comparisonProgress) * 44}px, 0)`,
						}"
					>
						<div class="flex flex-wrap items-end justify-between gap-4">
							<div class="min-w-0">
								<p class="font-serif text-xs font-semibold tracking-[0.22em] text-[#8470ff]">
									{{ getChapterCode("comparison") }} / WORTVERGLEICH
								</p>
								<h2
									class="mt-2 font-['Cormorant_Garamond',serif] text-[clamp(2rem,7.5vw,4.6rem)] font-normal leading-[0.92] tracking-[-0.04em] wrap-break-word sm:text-[clamp(2.4rem,5.5vw,4.6rem)]"
								>
									Eure Antworten
									<span class="font-['Bodoni_Moda',serif] italic">im Vergleich</span>
								</h2>
							</div>

							<div class="min-w-0 text-left sm:text-right">
								<p class="font-serif text-xs font-semibold tracking-[0.18em] text-[#252923]">
									{{ primaryTwin.sharedAnswersCount }} / {{ primaryTwin.comparableAnswersCount }}
									ÜBEREINSTIMMEND
								</p>
								<p class="mt-0.5 font-serif text-[11px] text-[#252923]/65">
									{{ stopReasonLabel }}
								</p>
							</div>
						</div>

						<!-- Centered Multi-Row Word Comparison Cards (Full Unclipped Text) -->
						<div class="mt-7 flex flex-wrap justify-center gap-4 sm:mt-8">
							<article
								v-for="item in answerComparisons"
								:key="item.questionId"
								class="flex min-w-0 flex-col justify-between border bg-[#E5E7E7]/82 p-5 backdrop-blur-md transition-colors sm:p-6"
								:class="[
									comparisonCardWidthClass,
									item.matched ? 'border-[#8470ff]/65' : 'border-[#252923]/20',
								]"
							>
								<div class="min-w-0">
									<!-- Concept Header & Match Pill -->
									<div class="flex items-start justify-between gap-3">
										<p
											class="min-w-0 font-serif text-[10px] font-semibold uppercase leading-snug tracking-[0.18em] text-[#252923]/60 wrap-break-word"
										>
											{{ formatVariableLabel(item.variable) }}
										</p>
										<span
											class="shrink-0 border px-2 py-0.5 font-serif text-[9px] font-semibold uppercase tracking-[0.14em]"
											:class="
												item.matched
													? 'border-[#8470ff]/50 bg-[#8470ff]/12 text-[#8470ff]'
													: item.outcomeType === 'skipped'
														? 'border-[#252923]/20 text-[#252923]/45'
														: 'border-[#252923]/25 text-[#252923]/65'
											"
										>
											{{
												item.matched
													? "Match"
													: item.outcomeType === "skipped"
														? "Übersprungen"
														: item.outcomeType === "recognized"
															? "Andere Wahl"
															: "Offen"
											}}
										</span>
									</div>

									<!-- Full-Width Stacked Comparison: User Raw Input & Twin Variant -->
									<div class="mt-4 space-y-3.5 border-t border-[#252923]/12 pt-4">
										<div class="min-w-0">
											<p
												class="font-serif text-[9px] font-semibold uppercase tracking-[0.2em] text-[#252923]/55"
											>
												DEINE EINGABE
											</p>
											<p
												class="mt-1 font-['Cormorant_Garamond',serif] text-2xl font-bold leading-[1.12] wrap-break-word hyphens-auto sm:text-[1.75rem]"
												:class="
													item.outcomeType === 'skipped' || !item.userRawText
														? 'italic font-normal text-[#252923]/40'
														: 'text-[#252923]'
												"
											>
												{{
													item.outcomeType === "skipped" || !item.userRawText
														? "—"
														: item.userRawText
												}}
											</p>
										</div>

										<div class="min-w-0 border-t border-[#252923]/10 pt-3">
											<p
												class="font-serif text-[9px] font-semibold uppercase tracking-[0.2em] text-[#252923]/55"
											>
												ZWILLING
											</p>
											<p
												class="mt-1 font-['Cormorant_Garamond',serif] text-2xl font-bold leading-[1.12] wrap-break-word hyphens-auto sm:text-[1.75rem]"
												:class="
													item.twinVariant
														? item.matched
															? 'text-[#8470ff]'
															: 'text-[#252923]'
														: 'italic font-normal text-[#252923]/40'
												"
											>
												{{ item.twinVariant ?? "—" }}
											</p>
										</div>
									</div>
								</div>

								<!-- Austria-Wide Dataset Percentage -->
								<div class="mt-4 border-t border-[#252923]/12 pt-3.5">
									<template v-if="item.sameVariantPercentage !== null">
										<div class="flex items-baseline justify-between gap-2 font-serif">
											<span class="text-[11px] tracking-[0.12em] text-[#252923]/65">
												Österreichweit gesagt
											</span>
											<span class="text-base font-bold text-[#8470ff] tabular-nums">
												{{ formatDatasetPercent(item.sameVariantPercentage) }}
											</span>
										</div>
										<div class="mt-2 h-1.5 w-full overflow-hidden bg-[#252923]/12">
											<div
												class="h-full bg-[#8470ff] transition-[width] duration-200"
												:style="{
													width: `${Math.min(100, item.sameVariantPercentage * comparisonProgress)}%`,
												}"
											/>
										</div>
									</template>
									<p v-else class="font-serif text-[11px] italic text-[#252923]/50">
										{{
											item.outcomeType === "skipped"
												? "Frage übersprungen"
												: "Nicht im Österreich-Datensatz erfasst"
										}}
									</p>
								</div>
							</article>
						</div>
					</div>
				</section>

				<!-- ACT 3 — CHAPTER 03: CHARAKTERISTISCHE WÖRTER (PINNED STICKY SCROLLYTELLING) -->
				<section
					v-if="signatureWords.length > 0"
					ref="wordsRunwayRef"
					class="relative w-full"
					:style="wordsRunwayHeightStyle"
				>
					<div
						class="sticky top-0 flex h-svh w-full flex-col justify-between overflow-x-clip px-4 py-6 sm:px-10 sm:py-12 lg:pr-28"
					>
						<div
							class="mx-auto flex w-full min-w-0 max-w-6xl items-center justify-between gap-3 sm:gap-4"
						>
							<div class="min-w-0">
								<p class="font-serif text-xs font-semibold tracking-[0.22em] text-[#8470ff]">
									{{ getChapterCode("words") }} / CHARAKTERISTISCHE WÖRTER
								</p>
								<p class="mt-1 font-serif text-xs text-[#252923]/65">
									Scrolle weiter, um die regionalen Schlüsselwörter deines Zwillings zu entdecken
								</p>
							</div>
							<span
								class="shrink-0 font-['Bodoni_Moda',serif] text-2xl font-bold tracking-[-0.04em] tabular-nums sm:text-3xl"
							>
								0{{ activeWordIndex + 1 }}
								<span class="text-base font-normal text-[#252923]/45">
									/ 0{{ signatureWords.length }}
								</span>
							</span>
						</div>

						<!-- Centered Active Word Showcase -->
						<div
							class="relative mx-auto flex min-h-0 w-full min-w-0 max-w-5xl flex-1 items-center justify-center"
						>
							<div
								v-if="activeWord"
								:key="activeWord.questionId"
								class="word-stage-card w-full min-w-0 border border-[#252923]/25 bg-[#E5E7E7]/78 p-5 backdrop-blur-md sm:p-12"
							>
								<div class="flex flex-wrap items-center justify-between gap-2 sm:gap-3">
									<span
										class="min-w-0 font-serif text-[11px] font-semibold uppercase tracking-[0.2em] text-[#252923]/65 wrap-break-word sm:tracking-[0.22em]"
									>
										{{ formatVariableLabel(activeWord.variable) }}
									</span>
									<span
										class="shrink-0 border border-[#252923]/25 px-2.5 py-0.5 font-mono text-[11px] text-[#252923]/70"
									>
										{{ activeWord.questionId }}
									</span>
								</div>

								<h3
									class="mt-4 w-full max-w-full font-['Bodoni_Moda',serif] text-[clamp(1.85rem,8.5vw,8.2rem)] font-extrabold leading-[0.92] tracking-[-0.05em] wrap-break-word hyphens-auto sm:mt-5 sm:text-[clamp(3.2rem,10vw,8.2rem)] sm:leading-[0.88] sm:tracking-[-0.065em]"
								>
									„{{ activeWord.word }}“
								</h3>

								<div
									class="mt-6 grid gap-5 border-t border-[#252923]/15 pt-5 sm:mt-8 sm:grid-cols-2 sm:gap-6 sm:pt-6"
								>
									<div class="min-w-0">
										<div
											class="flex items-baseline justify-between gap-2 font-serif text-xs tracking-[0.16em] sm:tracking-[0.18em]"
										>
											<span class="text-[#252923]/65">REGIONALER LIFT</span>
											<span class="shrink-0 text-lg font-bold text-[#8470ff] tabular-nums">
												{{ formatLift(activeWord.lift) }}
											</span>
										</div>
										<div class="mt-2.5 h-2 w-full overflow-hidden bg-[#252923]/12">
											<div
												class="h-full bg-[#8470ff] transition-all duration-500 ease-out"
												:style="{ width: `${clamp01(activeWord.lift / maxLift) * 100}%` }"
											/>
										</div>
										<p class="mt-2 font-serif text-xs text-[#252923]/70 wrap-break-word">
											{{ formatLift(activeWord.lift) }} häufiger in {{ primaryTwin.bundesland }} als
											im österreichischen Durchschnitt
										</p>
									</div>

									<div
										class="flex min-w-0 flex-col justify-between sm:border-l sm:border-[#252923]/15 sm:pl-6"
									>
										<p
											class="font-serif text-[10px] font-semibold uppercase tracking-[0.2em] text-[#252923]/65"
										>
											REGIONALE NENNUNGEN
										</p>
										<p
											class="mt-1 font-['Bodoni_Moda',serif] text-4xl font-bold leading-none tabular-nums sm:text-5xl"
										>
											{{ activeWord.regionalCount }}
										</p>
										<p class="mt-2 font-serif text-xs text-[#252923]/70 wrap-break-word">
											Teilnehmende in {{ primaryTwin.bundesland }} nutzen diese Variante
										</p>
									</div>
								</div>
							</div>
						</div>

						<!-- Interactive Word Stepper -->
						<div class="mx-auto flex w-full max-w-5xl flex-wrap items-center justify-center gap-2">
							<button
								v-for="(item, idx) in signatureWords"
								:key="item.questionId"
								type="button"
								class="max-w-full border px-2.5 py-1.5 font-serif text-[11px] tracking-[0.12em] transition-all duration-300 wrap-break-word focus-visible:border-[#8470ff] focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#8470ff] focus-visible:ring-offset-2 focus-visible:ring-offset-[#E5E7E7] sm:px-3.5 sm:py-2 sm:text-xs sm:tracking-[0.14em]"
								:class="
									activeWordIndex === idx
										? 'border-[#252923] bg-[#252923] text-[#E5E7E7]'
										: 'border-[#252923]/25 bg-[#E5E7E7]/70 text-[#252923]/75 backdrop-blur-sm hover:border-[#252923]'
								"
								@click="scrollToWord(idx)"
							>
								<span class="mr-1.5 opacity-60 sm:mr-2">0{{ idx + 1 }}</span>
								<span>{{ item.word }}</span>
							</button>
						</div>
					</div>
				</section>

				<!-- ACT 3 — CHAPTER 04: WEITERE DIALEKT-VERWANDTE -->
				<section
					v-if="runnerUpTwins.length > 0"
					ref="runnersRef"
					class="relative flex min-h-svh w-full items-center px-4 py-16 sm:px-10 sm:py-20 lg:pr-28"
				>
					<div
						class="mx-auto w-full min-w-0 max-w-6xl"
						:style="{
							opacity: 0.2 + runnersProgress * 0.8,
							transform: `translate3d(0, ${(1 - runnersProgress) * 44}px, 0)`,
						}"
					>
						<p class="font-serif text-xs font-semibold tracking-[0.22em] text-[#8470ff]">
							{{ getChapterCode("runners") }} / WEITERE DIALEKT-VERWANDTE
						</p>
						<h2
							class="mt-3 font-['Cormorant_Garamond',serif] text-[clamp(2rem,7.5vw,5rem)] font-normal leading-[0.92] tracking-[-0.04em] wrap-break-word sm:text-[clamp(2.5rem,6vw,5rem)]"
						>
							Nächste sprachliche
							<span class="font-['Bodoni_Moda',serif] italic">Nachbarn</span>
						</h2>

						<div class="mt-8 grid gap-5 sm:mt-10 sm:gap-6 md:grid-cols-2">
							<article
								v-for="(twin, idx) in runnerUpTwins"
								:key="twin.anonCode"
								class="flex min-w-0 flex-col justify-between border bg-[#E5E7E7]/78 p-5 backdrop-blur-md transition-[transform,border-color] duration-300 sm:p-8"
								:class="
									focusedNeighborId === twin.anonCode
										? 'border-[#8470ff]'
										: 'border-[#252923]/25 hover:border-[#252923]/55'
								"
								:style="{
									transform: `translate3d(0, ${(1 - runnersProgress) * (24 + idx * 18)}px, 0)`,
								}"
								@mouseenter="hoveredNeighborId = twin.anonCode"
								@mouseleave="hoveredNeighborId = null"
								@click="toggleSelectedNeighbor(twin.anonCode)"
							>
								<div class="min-w-0">
									<div class="flex items-start justify-between gap-3 sm:gap-4">
										<div class="min-w-0 flex-1">
											<p
												class="font-serif text-[10px] font-semibold tracking-[0.18em] text-[#252923]/60 wrap-break-word sm:tracking-[0.22em]"
											>
												PLATZ 0{{ idx + 2 }}
												<template v-if="twin.plz"> · {{ twin.plz }}</template>
												· {{ twin.bundesland.toUpperCase() }}
											</p>
											<h3
												class="mt-1 font-['Bodoni_Moda',serif] text-2xl font-bold leading-tight tracking-[-0.04em] wrap-break-word hyphens-auto sm:text-4xl"
											>
												{{ twin.ort ?? twin.bundesland }}
											</h3>
											<p
												class="mt-1 font-['Cormorant_Garamond',serif] text-lg italic text-[#252923]/80 wrap-break-word hyphens-auto sm:text-xl"
											>
												{{ twin.dialectName ?? "Dialekt" }}
												<span v-if="twin.birthDecade"> · {{ twin.birthDecade }}</span>
												<span v-if="twin.gender"> · {{ formatGender(twin.gender) }}</span>
											</p>
										</div>
										<span
											class="shrink-0 font-['Bodoni_Moda',serif] text-2xl font-bold text-[#8470ff] tabular-nums sm:text-3xl"
										>
											{{ formatPercent(twin.matchScore) }}
										</span>
									</div>

									<div
										v-if="twin.isStudent !== null || twin.jobDescription"
										class="mt-4 flex flex-wrap items-center gap-2 font-serif text-xs text-[#252923]/80"
									>
										<span
											v-if="twin.isStudent === true"
											class="shrink-0 border border-[#8470ff]/50 bg-[#8470ff]/12 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-[#8470ff]"
										>
											{{ formatStudentStatus(twin) }}
										</span>
										<span v-if="twin.jobDescription" class="min-w-0 wrap-break-word hyphens-auto">
											<span class="text-[#252923]/55">
												{{ formatOccupationLabel(twin.isStudent) }}:
											</span>
											<strong class="font-semibold text-[#252923]">
												{{ twin.jobDescription }}
											</strong>
										</span>
										<span v-else-if="twin.isStudent === false" class="text-[#252923]/60">
											Nicht studierend
										</span>
									</div>

									<div
										class="mt-5 flex flex-wrap gap-x-5 gap-y-1 border-y border-[#252923]/15 py-3 font-serif text-xs text-[#252923]/70"
									>
										<span>
											Gemeinsam:
											<strong
												>{{ twin.sharedAnswersCount }}/{{ twin.comparableAnswersCount }}</strong
											>
										</span>
										<span>Korpus: <strong>{{ twin.answeredCount }}</strong> Antworten</span>
										<span class="font-mono text-[11px] break-all">{{ twin.anonCode }}</span>
									</div>

									<div v-if="twin.signatureWords.length > 0" class="mt-5">
										<p
											class="font-serif text-[10px] font-semibold tracking-[0.2em] text-[#252923]/60"
										>
											TYPISCHE WÖRTER
										</p>
										<div class="mt-2.5 flex flex-wrap gap-2">
											<span
												v-for="word in twin.signatureWords"
												:key="word.questionId"
												class="inline-flex max-w-full flex-wrap items-baseline gap-2 border border-[#252923]/20 bg-[#E5E7E7]/80 px-3 py-1.5 font-serif text-xs"
											>
												<strong class="font-['Cormorant_Garamond',serif] text-base wrap-break-word">
													{{ word.word }}
												</strong>
												<span class="shrink-0 text-[#8470ff] tabular-nums">
													{{ formatLift(word.lift) }}
												</span>
											</span>
										</div>
									</div>
								</div>
							</article>
						</div>

						<!-- 3D Austria GLB Map for Nächste sprachliche Nachbarn -->
						<div v-if="neighborMapPins.length > 0" class="mt-6 w-full min-w-0">
							<ClientOnly>
								<AustriaPinMap
									:pins="neighborMapPins"
									:active-pin-id="focusedNeighborId"
									label="NÄCHSTE NACHBARN"
									@hover-pin="(id) => (hoveredNeighborId = id)"
									@select-pin="toggleSelectedNeighbor"
								/>
							</ClientOnly>
						</div>
					</div>
				</section>

				<!-- ACT 3 — CHAPTER 03: REGIONALE VERTEILUNG (ALL REGIONS BAR CHART) -->
				<section
					v-if="regionBars.length > 0"
					ref="regionsRef"
					class="relative flex min-h-svh w-full items-center px-4 py-16 sm:px-10 sm:py-20 lg:pr-28"
				>
					<div
						class="mx-auto w-full min-w-0 max-w-6xl"
						:style="{
							opacity: 0.2 + regionsProgress * 0.8,
							transform: `translate3d(0, ${(1 - regionsProgress) * 44}px, 0)`,
						}"
					>
						<div class="flex flex-wrap items-end justify-between gap-4">
							<div class="min-w-0">
								<p class="font-serif text-xs font-semibold tracking-[0.22em] text-[#8470ff]">
									{{ getChapterCode("regions") }} / REGIONALE VERTEILUNG
								</p>
								<h2
									class="mt-2 font-['Cormorant_Garamond',serif] text-[clamp(2rem,7.5vw,5rem)] font-normal leading-[0.92] tracking-[-0.04em] wrap-break-word sm:text-[clamp(2.5rem,6vw,5rem)]"
								>
									Wie sehr du zu allen
									<span class="font-['Bodoni_Moda',serif] italic">Regionen</span> passt
								</h2>
							</div>

							<div v-if="leadingRegion" class="min-w-0 text-left sm:text-right">
								<p class="font-serif text-[10px] font-semibold tracking-[0.2em] text-[#252923]/60">
									STÄRKSTE REGION
								</p>
								<p
									class="mt-1 font-['Bodoni_Moda',serif] text-2xl font-bold wrap-break-word sm:text-3xl"
								>
									{{ leadingRegion.bundesland }}
									<span class="text-[#8470ff] tabular-nums">
										{{ formatPercent(leadingRegion.probability) }}
									</span>
								</p>
							</div>
						</div>

						<!-- Unified Horizontal Bar Chart for All Austrian Regions -->
						<div
							class="mt-8 border border-[#252923]/25 bg-[#E5E7E7]/80 p-4 backdrop-blur-md sm:mt-10 sm:p-8"
						>
							<div
								class="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-[#252923]/15 pb-3 font-serif text-[10px] font-semibold uppercase tracking-[0.14em] text-[#252923]/60 sm:tracking-[0.2em]"
							>
								<span>BUNDESLAND</span>
								<span>ÜBEREINSTIMMUNG (%)</span>
							</div>

							<div class="space-y-3.5 sm:space-y-4">
								<div
									v-for="(region, idx) in regionBars"
									:key="region.bundesland"
									class="grid grid-cols-[6.75rem_minmax(0,1fr)_3rem] items-center gap-2.5 sm:grid-cols-[minmax(9.5rem,12rem)_minmax(0,1fr)_5.5rem] sm:gap-5"
								>
									<div class="flex min-w-0 items-center gap-2">
										<span
											class="truncate font-serif text-xs sm:text-sm"
											:class="
												idx === 0
													? 'font-bold text-[#252923]'
													: region.probability > 0
														? 'font-medium text-[#252923]/85'
														: 'text-[#252923]/45'
											"
										>
											{{ region.bundesland }}
										</span>
										<span
											v-if="region.bundesland === primaryTwin.bundesland"
											class="hidden shrink-0 border border-[#8470ff]/50 bg-[#8470ff]/12 px-1.5 py-0.5 font-serif text-[8px] font-semibold uppercase tracking-[0.14em] text-[#8470ff] sm:inline-block"
										>
											Zwilling
										</span>
									</div>

									<!-- Bar Track with Architectural 25% Scale Ticks -->
									<div class="relative h-6 w-full overflow-hidden bg-[#252923]/10 sm:h-7">
										<span
											class="pointer-events-none absolute inset-y-0 left-1/4 w-px bg-[#252923]/10"
										/>
										<span
											class="pointer-events-none absolute inset-y-0 left-1/2 w-px bg-[#252923]/10"
										/>
										<span
											class="pointer-events-none absolute inset-y-0 left-3/4 w-px bg-[#252923]/10"
										/>
										<div
											class="h-full transition-[width] duration-200 ease-out"
											:class="
												idx === 0
													? 'bg-[#8470ff]'
													: idx <= 2 && region.probability > 0
														? 'bg-[#8470ff]/60'
														: 'bg-[#252923]/55'
											"
											:style="{
												width:
													region.probability > 0
														? `${Math.max(region.probability * 100 * regionsProgress, 0.8)}%`
														: '0%',
											}"
										/>
									</div>

									<div class="text-right font-serif tabular-nums">
										<span
											class="text-xs sm:text-sm"
											:class="
												idx === 0
													? 'font-bold text-[#8470ff]'
													: region.probability > 0
														? 'font-semibold text-[#252923]'
														: 'text-[#252923]/40'
											"
										>
											{{ formatPercent(region.probability) }}
										</span>
									</div>
								</div>
							</div>

							<!-- Axis Scale Footer -->
							<div
								class="mt-5 border-t border-[#252923]/15 pt-3 font-mono text-[10px] text-[#252923]/50"
							>
								<div
									class="grid grid-cols-[6.75rem_minmax(0,1fr)_3rem] items-center gap-2.5 sm:grid-cols-[minmax(9.5rem,12rem)_minmax(0,1fr)_5.5rem] sm:gap-5"
								>
									<span class="hidden font-serif uppercase tracking-[0.14em] sm:inline">
										Sicherheit: {{ formatPercent(props.result.regionalConfidence) }}
									</span>
									<span class="font-serif uppercase tracking-[0.12em] sm:hidden">Skala</span>
									<div class="flex min-w-0 justify-between">
										<span>0%</span>
										<span class="hidden sm:inline">25%</span>
										<span>50%</span>
										<span class="hidden sm:inline">75%</span>
										<span>100%</span>
									</div>
									<span />
								</div>
								<p class="mt-2 font-serif uppercase tracking-[0.14em] text-[#252923]/60 sm:hidden">
									Sicherheit: {{ formatPercent(props.result.regionalConfidence) }}
								</p>
							</div>
						</div>
					</div>
				</section>

				<!-- ACT 3 — CHAPTER 05: FINALE & NEUSTART -->
				<section
					ref="finaleRef"
					class="relative flex min-h-svh w-full flex-col items-center justify-center px-4 py-16 text-center sm:px-10 sm:py-20"
				>
					<div
						class="mx-auto w-full min-w-0 max-w-3xl border border-[#252923]/25 bg-[#E5E7E7]/78 px-5 py-10 backdrop-blur-md sm:px-14 sm:py-16"
						:style="{
							opacity: 0.25 + finaleProgress * 0.75,
							transform: `translate3d(0, ${(1 - finaleProgress) * 36}px, 0)`,
						}"
					>
						<p class="font-serif text-xs font-semibold tracking-[0.22em] text-[#8470ff]">
							{{ getChapterCode("finale") }} / DEIN DIALEKT-PROFIL
						</p>
						<h2
							class="mt-4 font-['Bodoni_Moda',serif] text-[clamp(2rem,7.5vw,5.5rem)] font-extrabold leading-[0.88] tracking-[-0.055em] wrap-break-word hyphens-auto sm:text-[clamp(2.6rem,7vw,5.5rem)] sm:tracking-[-0.065em]"
						>
							<template v-if="hasDistinctOrt">
								{{ primaryTwin.ort }},
								<span class="font-normal italic">{{ primaryTwin.bundesland }}</span>
							</template>
							<template v-else>{{ primaryTwin.bundesland }}</template>
						</h2>
						<p
							class="mx-auto mt-5 max-w-lg font-['Cormorant_Garamond',serif] text-xl leading-relaxed text-[#252923]/80 wrap-break-word sm:text-2xl"
						>
							{{ formatPercent(primaryTwin.matchScore) }} Übereinstimmung ·
							{{ primaryTwin.dialectName ?? "Dialekt" }} ·
							{{ primaryTwin.birthDecade ?? "Korpus-Profil" }}
							<template v-if="primaryTwin.gender">
								· {{ formatGender(primaryTwin.gender) }}
							</template>
							<template v-if="primaryTwin.isStudent === true">
								· {{ formatStudentStatus(primaryTwin) }}
							</template>
						</p>
						<p
							v-if="primaryTwin.jobDescription"
							class="mx-auto mt-2 max-w-lg font-serif text-xs tracking-[0.06em] text-[#252923]/65 wrap-break-word hyphens-auto sm:text-sm"
						>
							{{ formatOccupationLabel(primaryTwin.isStudent) }}: {{ primaryTwin.jobDescription }}
						</p>

						<div class="mt-9 flex flex-wrap items-center justify-center gap-3">
							<button
								type="button"
								class="group max-w-full border border-[#252923] bg-[#252923] px-6 py-3.5 font-serif text-xs font-semibold tracking-[0.2em] text-[#E5E7E7] transition-all duration-300 hover:bg-[#41483e] focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#8470ff] focus-visible:ring-offset-2 focus-visible:ring-offset-[#E5E7E7] sm:px-8 sm:py-4 sm:text-sm"
								@click="emit('restart')"
							>
								<span class="flex items-center gap-4">
									NOCHMAL SPIELEN
									<span class="transition-transform duration-300 group-hover:translate-x-1">→</span>
								</span>
							</button>

							<button
								type="button"
								class="max-w-full border border-[#252923]/50 bg-[#E5E7E7]/70 px-5 py-3.5 font-serif text-xs font-semibold tracking-[0.18em] text-[#252923] transition-all hover:border-[#252923] hover:bg-[#252923] hover:text-[#E5E7E7] focus-visible:border-[#8470ff] focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#8470ff] focus-visible:ring-offset-2 focus-visible:ring-offset-[#E5E7E7] sm:px-6 sm:py-4 sm:text-sm"
								@click="replayIntro"
							>
								INTRO WIEDERHOLEN
							</button>

							<button
								type="button"
								class="max-w-full border border-[#252923]/30 px-5 py-3.5 font-serif text-xs font-semibold tracking-[0.18em] text-[#252923]/80 transition-all hover:border-[#252923] hover:text-[#252923] focus-visible:border-[#8470ff] focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#8470ff] focus-visible:ring-offset-2 focus-visible:ring-offset-[#E5E7E7] sm:py-4 sm:text-sm"
								@click="scrollToChapter(0)"
							>
								NACH OBEN ↑
							</button>
						</div>
					</div>
				</section>
			</template>

			<!-- Fallback when insufficient dialect signal was detected -->
			<section
				v-else
				ref="fallbackRef"
				class="relative flex min-h-svh w-full flex-col items-center justify-center px-4 py-16 text-center sm:px-10"
			>
				<div
					class="mx-auto w-full min-w-0 max-w-2xl border border-[#252923]/25 bg-[#E5E7E7]/80 px-5 py-10 backdrop-blur-md sm:px-14 sm:py-16"
				>
					<p class="font-serif text-xs font-semibold tracking-[0.22em] text-[#8470ff]">
						ERGEBNIS / HINWEIS
					</p>
					<h2
						class="mt-4 font-['Cormorant_Garamond',serif] text-[clamp(1.9rem,6.5vw,4.5rem)] font-normal leading-[0.95] tracking-[-0.04em] wrap-break-word sm:text-[clamp(2.4rem,6vw,4.5rem)]"
					>
						Noch kein eindeutiger
						<span class="font-['Bodoni_Moda',serif] font-bold italic">Zwilling</span>
					</h2>
					<p
						class="mt-5 font-serif text-sm leading-relaxed text-[#252923]/80 wrap-break-word sm:text-base"
					>
						{{ stopReasonLabel }}. Es wurden {{ props.result.recognizedCount }} von
						{{ props.result.stepsTaken }} Antworten im Dialekt-Korpus erkannt.
					</p>
					<div class="mt-8">
						<button
							type="button"
							class="group max-w-full border border-[#252923] bg-[#252923] px-6 py-3.5 font-serif text-xs font-semibold tracking-[0.2em] text-[#E5E7E7] transition-all duration-300 hover:bg-[#41483e] focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#8470ff] focus-visible:ring-offset-2 focus-visible:ring-offset-[#E5E7E7] sm:px-8 sm:py-4 sm:text-sm"
							@click="emit('restart')"
						>
							<span class="flex items-center gap-4">
								NOCHMAL VERSUCHEN
								<span class="transition-transform duration-300 group-hover:translate-x-1">→</span>
							</span>
						</button>
					</div>
				</div>
			</section>
		</div>
	</div>
</template>

<style scoped>
@keyframes intro-dot-pulse {
	0%,
	20% {
		opacity: 15%;
		transform: translateY(4px);
	}

	45%,
	75% {
		opacity: 100%;
		transform: translateY(0);
	}

	100% {
		opacity: 25%;
		transform: translateY(0);
	}
}

@keyframes intro-progress {
	from {
		transform: scaleX(0);
	}

	to {
		transform: scaleX(1);
	}
}

@keyframes scroll-cue-float {
	0%,
	100% {
		transform: translateY(0);
	}

	50% {
		transform: translateY(6px);
	}
}

@keyframes word-enter {
	from {
		opacity: 0%;
		transform: translateY(18px) scale(0.985);
	}

	to {
		opacity: 100%;
		transform: translateY(0) scale(1);
	}
}

.intro-dot {
	display: inline-block;
	animation: intro-dot-pulse 1.6s ease-in-out infinite;
}

.intro-dot-1 {
	animation-delay: 0s;
}

.intro-dot-2 {
	animation-delay: 0.22s;
}

.intro-dot-3 {
	animation-delay: 0.44s;
}

.intro-dot-4 {
	animation-delay: 0.66s;
}

.intro-progress-bar {
	transform-origin: left center;
	animation: intro-progress 2.85s cubic-bezier(0.22, 1, 0.36, 1) forwards;
}

.scroll-cue-arrow {
	animation: scroll-cue-float 1.8s ease-in-out infinite;
}

.word-stage-card {
	animation: word-enter 0.45s cubic-bezier(0.22, 1, 0.36, 1) both;
}
</style>
