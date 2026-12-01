<script setup lang="ts">
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

import { formatCoordinates, projectAustriaLatLng } from "@/lib/austria-geo";

export interface AustriaMapPin {
	id: string;
	lat: number;
	lng: number;
	label: string;
	plz?: string | null;
	sublabel?: string;
	badge?: string;
	isApproximate?: boolean;
}

const props = withDefaults(
	defineProps<{
		lat?: number;
		lng?: number;
		plz?: string | null;
		pins?: AustriaMapPin[];
		activePinId?: string | null;
		label?: string;
		sublabel?: string;
		isApproximate?: boolean;
		modelName?: string;
	}>(),
	{
		lat: undefined,
		lng: undefined,
		plz: null,
		pins: undefined,
		activePinId: null,
		label: undefined,
		sublabel: undefined,
		isApproximate: false,
		modelName: "austria_map",
	},
);

const emit = defineEmits<{
	hoverPin: [id: string | null];
	selectPin: [id: string];
}>();

interface WaveformPin {
	id: string;
	group: THREE.Group;
	rings: THREE.LineLoop[];
	dot: THREE.Mesh;
	speed: number;
	offset: number;
	maxRadius: number;
}

const canvasRef = ref<HTMLCanvasElement | null>(null);
const isLoading = ref(true);

const resolvedPins = computed<AustriaMapPin[]>(() => {
	if (props.pins && props.pins.length > 0) {
		return props.pins;
	}
	if (props.lat !== undefined && props.lng !== undefined) {
		return [
			{
				id: "primary",
				lat: props.lat,
				lng: props.lng,
				label: props.label ?? "Standort",
				plz: props.plz,
				sublabel: props.sublabel,
				isApproximate: props.isApproximate,
			},
		];
	}
	return [];
});

const isMultiPin = computed(() => Boolean(props.pins && props.pins.length > 0));

const headerTitle = computed(() => {
	if (!props.label) return "STANDORT IN ÖSTERREICH";
	if (!isMultiPin.value && props.plz) {
		return `STANDORT · ${props.plz} ${props.label}`;
	}
	return `STANDORT · ${props.label}`;
});

const hasAnyApproximate = computed(() =>
	resolvedPins.value.some((pin) => Boolean(pin.isApproximate)),
);

const headerCoords = computed(() => {
	const active = props.activePinId
		? resolvedPins.value.find((pin) => pin.id === props.activePinId)
		: resolvedPins.value[0];
	if (!active) return "";
	return formatCoordinates(active.lat, active.lng);
});

let scene: THREE.Scene | null = null;
let camera: THREE.PerspectiveCamera | null = null;
let renderer: THREE.WebGLRenderer | null = null;
let envMap: THREE.Texture | null = null;
let resizeObserver: ResizeObserver | null = null;

let currentModel: THREE.Group | null = null;
let waveformPins: WaveformPin[] = [];
const labelElements = new Map<string, HTMLElement>();
const leaderPaths = new Map<string, SVGPathElement>();
let viewportWidth = 0;
let viewportHeight = 0;

let modelBounds = new THREE.Box3();
let modelSize = new THREE.Vector3(1, 1, 1);
let modelRadius = 1;
const modelBasePosition = new THREE.Vector3();
const projectedPos = new THREE.Vector3();

function setLabelRef(id: string, el: unknown) {
	if (el instanceof HTMLElement) {
		labelElements.set(id, el);
	} else {
		labelElements.delete(id);
	}
}

function setLeaderPathRef(id: string, el: unknown) {
	if (el instanceof SVGPathElement) {
		leaderPaths.set(id, el);
	} else {
		leaderPaths.delete(id);
	}
}

let animationId = 0;
let floatingTime = 0;
const floatingSpeed = 0.75;
let floatingAmplitude = 0.08;

let targetRotationX = 0;
let targetRotationY = 0;
const hoverIntensity = 0.14;
const hoverSmoothness = 0.06;

const clock = new THREE.Clock();
const raycaster = new THREE.Raycaster();
const loader = new GLTFLoader();
loader.setMeshoptDecoder(MeshoptDecoder);

function fitCameraToModel() {
	if (!camera || !currentModel) return;

	const fov = THREE.MathUtils.degToRad(camera.fov);
	const halfTanFov = Math.tan(fov / 2);
	const aspect = Math.max(camera.aspect, 0.4);

	// Fit both height and width cleanly inside the container on wide desktop and narrow mobile
	const distY = (modelSize.y * 1.38) / (2 * halfTanFov);
	const distX = (modelSize.x * 1.18) / (2 * halfTanFov * aspect);
	const distance = Math.max(distX, distY) + modelSize.z * 0.5;

	camera.position.set(0, 0, distance);
	camera.near = Math.max(modelRadius / 1000, 0.001);
	camera.far = distance + modelRadius * 10;
	camera.updateProjectionMatrix();
}

function resize() {
	if (!canvasRef.value || !renderer || !camera) return;

	const { width, height } = canvasRef.value.getBoundingClientRect();
	if (width <= 0 || height <= 0) return;

	viewportWidth = width;
	viewportHeight = height;

	camera.aspect = width / height;
	camera.updateProjectionMatrix();
	renderer.setSize(width, height, false);
	fitCameraToModel();
}

function onMouseMove(event: MouseEvent) {
	if (!canvasRef.value) return;
	const rect = canvasRef.value.getBoundingClientRect();
	const mouseX = ((event.clientX - rect.left) / rect.width) * 2 - 1;
	const mouseY = ((event.clientY - rect.top) / rect.height) * 2 - 1;

	targetRotationY = mouseX * hoverIntensity;
	targetRotationX = -mouseY * hoverIntensity;
}

function onMouseLeave() {
	targetRotationX = 0;
	targetRotationY = 0;
}

function applyGlossyMaterial(model: THREE.Group) {
	model.traverse((child) => {
		if (!(child instanceof THREE.Mesh)) return;
		const materials = Array.isArray(child.material) ? child.material : [child.material];
		for (const material of materials) {
			if (material instanceof THREE.MeshStandardMaterial) {
				material.color.set("#c0c8d8");
				material.roughness = 0.1;
				material.metalness = 0.35;
			}
		}
	});
}

function disposeWaveformPins() {
	for (const pin of waveformPins) {
		if (currentModel) {
			currentModel.remove(pin.group);
		}
		pin.dot.geometry.dispose();
		(pin.dot.material as THREE.Material).dispose();
		for (const ring of pin.rings) {
			ring.geometry.dispose();
			(ring.material as THREE.Material).dispose();
		}
	}
	waveformPins = [];
}

/** Creates the exact organic 7-ring pulsing `#8470ff` waveform spot used in `model-viewer.vue`. */
function createWaveformPin(
	id: string,
	localPosition: THREE.Vector3,
	maxRadius: number,
	index: number,
): WaveformPin {
	const group = new THREE.Group();
	group.position.copy(localPosition);

	const dot = new THREE.Mesh(
		new THREE.SphereGeometry(maxRadius * 0.042, 20, 20),
		new THREE.MeshBasicMaterial({
			color: "#8470ff",
			transparent: true,
			opacity: 1,
			depthTest: false,
			toneMapped: false,
		}),
	);
	dot.renderOrder = 20;
	group.add(dot);

	const seed = 1.37 + index * 1.13;
	const points: THREE.Vector3[] = [];
	const segments = 180;

	for (let i = 0; i < segments; i++) {
		const angle = (i / segments) * Math.PI * 2;
		const variation =
			1 +
			0.17 * Math.sin(3 * angle + seed) +
			0.11 * Math.cos(2 * angle + seed * 0.7) +
			0.06 * Math.sin(5 * angle + seed * 1.3) +
			0.025 * Math.cos(7 * angle + seed);
		points.push(new THREE.Vector3(Math.cos(angle) * variation, Math.sin(angle) * variation, 0));
	}

	const rings: THREE.LineLoop[] = [];
	for (let i = 0; i < 7; i++) {
		const geometry = new THREE.BufferGeometry().setFromPoints(points);
		const material = new THREE.LineBasicMaterial({
			color: "#8470ff",
			transparent: true,
			opacity: 0,
			depthTest: false,
			depthWrite: false,
			toneMapped: false,
		});
		const ring = new THREE.LineLoop(geometry, material);
		ring.renderOrder = 10;
		ring.userData.phase = i / 7;
		group.add(ring);
		rings.push(ring);
	}

	return {
		id,
		group,
		rings,
		dot,
		speed: 0.42,
		offset: (index * 0.31) % 1,
		maxRadius,
	};
}

/**
 * Projects all pins onto the centered `austria_map.glb` front surface via Web Mercator bounds +
 * front-face raycasting and anchors each waveform pin in model space.
 */
function rebuildPins() {
	if (!currentModel) return;

	disposeWaveformPins();
	const pins = resolvedPins.value;
	if (pins.length === 0) return;

	const prevRotation = currentModel.rotation.clone();
	const prevPosition = currentModel.position.clone();

	// Temporarily align to resting neutral pose for exact orthogonal front-face projection
	currentModel.rotation.set(0, 0, 0);
	currentModel.position.copy(modelBasePosition);
	currentModel.updateMatrixWorld(true);

	const surfaceOffset = modelRadius * 0.008;
	const meshes: THREE.Mesh[] = [];
	currentModel.traverse((child) => {
		if (child instanceof THREE.Mesh) {
			meshes.push(child);
		}
	});

	const pinRadius = pins.length > 1 ? modelRadius * 0.23 : modelRadius * 0.28;

	pins.forEach((pin, idx) => {
		const { u, v } = projectAustriaLatLng(pin.lat, pin.lng);
		const targetX = modelBounds.min.x + u * modelSize.x;
		const targetY = modelBounds.min.y + v * modelSize.y;

		raycaster.set(
			new THREE.Vector3(targetX, targetY, modelBounds.max.z + modelSize.z * 2 + 1),
			new THREE.Vector3(0, 0, -1),
		);

		const hits = raycaster.intersectObjects(meshes, false);
		const worldPoint =
			hits.length > 0
				? hits[0]!.point.clone().add(new THREE.Vector3(0, 0, surfaceOffset))
				: new THREE.Vector3(targetX, targetY, modelBounds.max.z + surfaceOffset);

		const localPoint = currentModel!.worldToLocal(worldPoint);
		const created = createWaveformPin(pin.id, localPoint, pinRadius, idx);
		currentModel!.add(created.group);
		waveformPins.push(created);
	});

	// Restore current floating & hover pose synchronously before next paint
	currentModel.rotation.copy(prevRotation);
	currentModel.position.copy(prevPosition);
	currentModel.updateMatrixWorld(true);
}

function animateWaveformPins(elapsedTime: number) {
	if (waveformPins.length === 0) return;
	const duration = 3;
	const activeId = props.activePinId;

	for (const pin of waveformPins) {
		const isFocused = !activeId || pin.id === activeId;
		const opacityWeight = isFocused ? 0.92 : 0.3;
		const radiusBoost = activeId && pin.id === activeId ? 1.15 : 1;

		const dotMaterial = pin.dot.material as THREE.MeshBasicMaterial;
		dotMaterial.opacity = isFocused ? 1 : 0.45;
		pin.dot.scale.setScalar(activeId && pin.id === activeId ? 1.25 : 1);

		for (const ring of pin.rings) {
			const ringPhase = (ring.userData.phase as number | undefined) ?? 0;
			const phase = ((elapsedTime * pin.speed) / duration + ringPhase + pin.offset) % 1;
			const radius = pin.maxRadius * radiusBoost * (0.08 + phase * 0.48);
			ring.scale.setScalar(radius);

			const fadeIn = THREE.MathUtils.smoothstep(phase, 0, 0.08);
			const fadeOut = 1 - THREE.MathUtils.smoothstep(phase, 0.72, 1);
			const material = ring.material as THREE.LineBasicMaterial;
			material.opacity = fadeIn * fadeOut * opacityWeight;
		}
	}
}

/**
 * Projects each 3D waveform pin into 2D canvas space and draws a single crisp leader line from the
 * dot with the place name resting directly on top of the line (updated directly at 60fps).
 */
function updateCalloutLines() {
	if (!camera || viewportWidth <= 0 || viewportHeight <= 0 || waveformPins.length === 0) return;

	const screenPoints: Array<{
		id: string;
		x: number;
		y: number;
		dirX: 1 | -1;
		dirY: 1 | -1;
		visible: boolean;
	}> = [];

	for (const pin of waveformPins) {
		pin.group.getWorldPosition(projectedPos);
		projectedPos.project(camera);

		const visible = projectedPos.z >= -1 && projectedPos.z <= 1;
		const x = (projectedPos.x * 0.5 + 0.5) * viewportWidth;
		const y = (-projectedPos.y * 0.5 + 0.5) * viewportHeight;

		// Aim inward away from outer edges so the leader line and name stay inside the canvas
		const dirX: 1 | -1 = x > viewportWidth * 0.6 ? -1 : 1;
		const dirY: 1 | -1 = y < viewportHeight * 0.34 ? 1 : -1;

		screenPoints.push({ id: pin.id, x, y, dirX, dirY, visible });
	}

	// Fan nearby pins in opposite directions so leader lines and names don't overlap
	for (let i = 0; i < screenPoints.length; i++) {
		const a = screenPoints[i]!;
		for (let j = i + 1; j < screenPoints.length; j++) {
			const b = screenPoints[j]!;
			if (Math.abs(a.x - b.x) < 130 && Math.abs(a.y - b.y) < 64) {
				if (a.dirY === b.dirY) {
					if (b.y >= a.y) {
						b.dirY = 1;
						a.dirY = -1;
					} else {
						a.dirY = 1;
						b.dirY = -1;
					}
				}
				if (Math.abs(a.y - b.y) < 28 && a.dirX === b.dirX) {
					b.dirX = b.x >= a.x ? 1 : -1;
					a.dirX = b.dirX === 1 ? -1 : 1;
				}
			}
		}
	}

	const stemX = 24;
	const stemY = 24;
	const padEdge = 12;

	for (const pt of screenPoints) {
		const labelEl = labelElements.get(pt.id);
		const pathEl = leaderPaths.get(pt.id);
		if (!labelEl || !pathEl) continue;

		if (!pt.visible) {
			labelEl.style.visibility = "hidden";
			pathEl.style.visibility = "hidden";
			continue;
		}

		const labelW = Math.max(labelEl.offsetWidth || 64, 42);
		const shelfLen = labelW + 14;

		// Flip horizontal direction if the full leader + shelf wouldn't fit on that side
		let dirX = pt.dirX;
		if (dirX === 1 && pt.x + stemX + shelfLen > viewportWidth - padEdge) {
			dirX = -1;
		} else if (dirX === -1 && pt.x - stemX - shelfLen < padEdge) {
			dirX = 1;
		}

		const kneeX = THREE.MathUtils.clamp(
			pt.x + dirX * stemX,
			padEdge,
			Math.max(padEdge, viewportWidth - padEdge),
		);
		const kneeY = THREE.MathUtils.clamp(
			pt.y + pt.dirY * stemY,
			28,
			Math.max(28, viewportHeight - 14),
		);
		const endX = THREE.MathUtils.clamp(
			kneeX + dirX * shelfLen,
			padEdge,
			Math.max(padEdge, viewportWidth - padEdge),
		);

		pathEl.setAttribute(
			"d",
			`M ${pt.x.toFixed(1)} ${pt.y.toFixed(1)} L ${kneeX.toFixed(1)} ${kneeY.toFixed(1)} L ${endX.toFixed(1)} ${kneeY.toFixed(1)}`,
		);
		pathEl.style.visibility = "visible";

		// Rest the name directly on top of the horizontal line segment
		const textAnchorX = dirX === 1 ? kneeX + 6 : endX + 6;
		labelEl.style.transform = `translate3d(${textAnchorX.toFixed(1)}px, ${(kneeY - 3).toFixed(1)}px, 0) translateY(-100%)`;
		labelEl.style.visibility = "visible";
	}
}

function loadAustriaModel() {
	isLoading.value = true;
	const url = `/assets/models/${props.modelName}.glb`;

	loader.load(
		url,
		(gltf) => {
			if (!scene) return;

			disposeWaveformPins();
			if (currentModel) {
				scene.remove(currentModel);
			}

			const model = gltf.scene;
			model.scale.set(1.5, 1.5, 1.5);
			model.rotation.set(0, 0, 0);
			applyGlossyMaterial(model);

			const rawBox = new THREE.Box3().setFromObject(model);
			const center = rawBox.getCenter(new THREE.Vector3());
			model.position.sub(center);
			modelBasePosition.copy(model.position);
			model.updateMatrixWorld(true);

			modelBounds = new THREE.Box3().setFromObject(model);
			modelSize = modelBounds.getSize(new THREE.Vector3());
			const sphere = modelBounds.getBoundingSphere(new THREE.Sphere());
			modelRadius = Math.max(sphere.radius, 0.01);
			floatingAmplitude = modelRadius * 0.025;

			scene.add(model);
			currentModel = model;

			fitCameraToModel();
			rebuildPins();
			isLoading.value = false;
		},
		undefined,
		(error) => {
			console.error("Could not load Austria map model:", error);
			isLoading.value = false;
		},
	);
}

watch(
	resolvedPins,
	() => {
		rebuildPins();
	},
	{ deep: true },
);

onMounted(() => {
	if (!canvasRef.value) return;

	scene = new THREE.Scene();

	camera = new THREE.PerspectiveCamera(42, 1, 0.01, 1000);

	// Match studio lighting from model-viewer.vue
	scene.add(new THREE.AmbientLight(0xffffff, 0.6));

	const keyLight = new THREE.DirectionalLight(0xffffff, 4);
	keyLight.position.set(5, 8, 6);
	scene.add(keyLight);

	const fillLight = new THREE.DirectionalLight(0xffffff, 2);
	fillLight.position.set(-5, 3, 4);
	scene.add(fillLight);

	const rimLight = new THREE.DirectionalLight(0xffffff, 5);
	rimLight.position.set(-3, 5, -6);
	scene.add(rimLight);

	renderer = new THREE.WebGLRenderer({
		canvas: canvasRef.value,
		antialias: true,
		alpha: true,
	});
	renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

	const pmremGenerator = new THREE.PMREMGenerator(renderer);
	const environment = new RoomEnvironment();
	envMap = pmremGenerator.fromScene(environment).texture;
	scene.environment = envMap;
	scene.environmentIntensity = 2;
	environment.dispose();
	pmremGenerator.dispose();

	resize();
	resizeObserver = new ResizeObserver(resize);
	resizeObserver.observe(canvasRef.value);

	canvasRef.value.addEventListener("mousemove", onMouseMove);
	canvasRef.value.addEventListener("mouseleave", onMouseLeave);

	function tick() {
		const deltaTime = Math.min(clock.getDelta(), 0.05);
		floatingTime += deltaTime * floatingSpeed;

		if (currentModel) {
			currentModel.rotation.x = THREE.MathUtils.lerp(
				currentModel.rotation.x,
				targetRotationX,
				hoverSmoothness,
			);
			currentModel.rotation.y = THREE.MathUtils.lerp(
				currentModel.rotation.y,
				targetRotationY,
				hoverSmoothness,
			);
			currentModel.position.y = modelBasePosition.y + Math.sin(floatingTime) * floatingAmplitude;
			currentModel.updateMatrixWorld();
		}

		animateWaveformPins(clock.elapsedTime);

		if (scene && camera && renderer) {
			renderer.render(scene, camera);
			updateCalloutLines();
		}

		animationId = requestAnimationFrame(tick);
	}

	tick();
	loadAustriaModel();
});

onBeforeUnmount(() => {
	cancelAnimationFrame(animationId);
	resizeObserver?.disconnect();
	canvasRef.value?.removeEventListener("mousemove", onMouseMove);
	canvasRef.value?.removeEventListener("mouseleave", onMouseLeave);

	disposeWaveformPins();

	if (currentModel && scene) {
		scene.remove(currentModel);
		currentModel.traverse((object) => {
			if (object instanceof THREE.Mesh) {
				object.geometry.dispose();
				const materials = Array.isArray(object.material) ? object.material : [object.material];
				for (const material of materials) {
					material.dispose();
				}
			}
		});
		currentModel = null;
	}

	envMap?.dispose();
	envMap = null;
	renderer?.dispose();
	renderer = null;
	scene = null;
	camera = null;
});
</script>

<template>
	<div
		class="relative w-full min-w-0 max-w-full overflow-hidden border border-[#252923]/20 bg-[#E5E7E7]/65 backdrop-blur-md transition-opacity duration-500"
	>
		<!-- Top Architectural Metadata Bar -->
		<div
			class="flex flex-wrap items-center justify-between gap-2 border-b border-[#252923]/15 px-3.5 py-2.5 font-serif text-[10px] tracking-[0.14em] sm:px-5 sm:tracking-[0.2em]"
		>
			<div class="flex min-w-0 items-center gap-2.5">
				<span class="inline-block size-2 shrink-0 rounded-full bg-[#8470ff]" />
				<span class="font-semibold uppercase text-[#252923] wrap-break-word">
					{{ headerTitle }}
				</span>
				<span v-if="sublabel" class="hidden text-[#252923]/60 sm:inline"> / {{ sublabel }} </span>
			</div>

			<div
				class="flex min-w-0 flex-wrap items-center gap-2.5 font-mono text-[10px] text-[#252923]/75"
			>
				<span v-if="!isMultiPin && headerCoords" class="tabular-nums">{{ headerCoords }}</span>
				<span v-else-if="isMultiPin" class="font-serif tracking-[0.16em] text-[#252923]/65">
					{{ resolvedPins.length }} STANDORTE
				</span>
				<span
					v-if="hasAnyApproximate"
					class="border border-[#252923]/30 bg-[#252923]/5 px-1.5 py-0.5 font-serif text-[9px] font-semibold tracking-[0.16em] text-[#252923]/70"
				>
					REGION
				</span>
			</div>
		</div>

		<!-- Interactive 3D Austria GLB Canvas -->
		<div class="relative h-60 w-full overflow-hidden sm:h-72 md:h-80">
			<canvas ref="canvasRef" class="block h-full w-full cursor-grab active:cursor-grabbing" />

			<!-- Minimal Leader Lines & Place Names -->
			<div v-if="!isLoading" class="pointer-events-none absolute inset-0 overflow-hidden">
				<svg class="absolute inset-0 h-full w-full" aria-hidden="true">
					<path
						v-for="pin in resolvedPins"
						:key="`line-${pin.id}`"
						:ref="(el) => setLeaderPathRef(pin.id, el)"
						d=""
						fill="none"
						stroke-width="1"
						stroke-linecap="round"
						stroke-linejoin="round"
						style="visibility: hidden"
						class="transition-[stroke,opacity] duration-200"
						:class="
							!activePinId || activePinId === pin.id
								? activePinId === pin.id
									? 'stroke-[#8470ff] opacity-100'
									: 'stroke-[#252923]/75 opacity-100'
								: 'stroke-[#252923]/30 opacity-40'
						"
					/>
				</svg>

				<button
					v-for="pin in resolvedPins"
					:key="pin.id"
					:ref="(el) => setLabelRef(pin.id, el)"
					type="button"
					tabindex="-1"
					style="visibility: hidden"
					class="pin-line-label pointer-events-auto absolute left-0 top-0 whitespace-nowrap font-['Cormorant_Garamond',serif] text-base font-semibold leading-none tracking-[-0.01em] transition-[color,opacity] duration-200 sm:text-lg"
					:class="
						!activePinId || activePinId === pin.id
							? activePinId === pin.id
								? 'z-20 text-[#8470ff] opacity-100'
								: 'z-10 text-[#252923] opacity-100 hover:text-[#8470ff]'
							: 'z-0 text-[#252923]/55 opacity-40 hover:opacity-100'
					"
					@mouseenter="emit('hoverPin', pin.id)"
					@mouseleave="emit('hoverPin', null)"
					@click.stop="emit('selectPin', pin.id)"
				>
					{{ pin.label }}
				</button>
			</div>

			<div
				v-if="isLoading"
				class="pointer-events-none absolute inset-0 flex items-center justify-center font-serif text-[11px] tracking-[0.22em] text-[#252923]/60"
			>
				KARTE WIRD GELADEN …
			</div>
		</div>

		<!-- Multi-Pin Legend Bar (interactive spotlighting for Nächste Nachbarn) -->
		<div
			v-if="isMultiPin"
			class="flex flex-wrap items-center gap-2 border-t border-[#252923]/15 px-3.5 py-3 sm:px-5"
		>
			<button
				v-for="pin in resolvedPins"
				:key="pin.id"
				type="button"
				class="flex max-w-full flex-wrap items-center gap-x-2 gap-y-1 border px-3 py-1.5 text-left font-serif text-[11px] tracking-[0.12em] transition-all duration-200 focus-visible:border-[#8470ff] focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#8470ff]/60"
				:class="
					activePinId === pin.id
						? 'border-[#8470ff] bg-[#8470ff]/12 text-[#252923]'
						: 'border-[#252923]/20 bg-[#E5E7E7]/75 text-[#252923]/80 hover:border-[#252923]/60'
				"
				@mouseenter="emit('hoverPin', pin.id)"
				@mouseleave="emit('hoverPin', null)"
				@click="emit('selectPin', pin.id)"
			>
				<span class="inline-block size-2 shrink-0 rounded-full bg-[#8470ff]" />
				<span v-if="pin.badge" class="font-semibold text-[#8470ff]">{{ pin.badge }}</span>
				<span v-if="pin.plz" class="font-mono text-[10px] text-[#252923]/65 tabular-nums">
					{{ pin.plz }}
				</span>
				<span class="font-semibold wrap-break-word">{{ pin.label }}</span>
				<span class="hidden font-mono text-[10px] text-[#252923]/60 tabular-nums sm:inline">
					{{ formatCoordinates(pin.lat, pin.lng) }}
				</span>
			</button>
		</div>
	</div>
</template>

<style scoped>
.pin-line-label {
	text-shadow: 0 0 8px rgb(229 231 231 / 92%);
}
</style>
