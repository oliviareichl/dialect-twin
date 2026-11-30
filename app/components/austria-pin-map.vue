<script setup lang="ts">
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

import { formatCoordinates, projectAustriaLatLng } from "@/lib/austria-geo";

const props = withDefaults(
	defineProps<{
		lat: number;
		lng: number;
		label?: string;
		sublabel?: string;
		isMock?: boolean;
		modelName?: string;
	}>(),
	{
		label: undefined,
		sublabel: undefined,
		isMock: false,
		modelName: "austria_map",
	},
);

interface WaveformPin {
	group: THREE.Group;
	rings: THREE.LineLoop[];
	dot: THREE.Mesh;
	speed: number;
	maxRadius: number;
}

const canvasRef = ref<HTMLCanvasElement | null>(null);
const isLoading = ref(true);

const formattedCoords = computed(() => formatCoordinates(props.lat, props.lng));

let scene: THREE.Scene | null = null;
let camera: THREE.PerspectiveCamera | null = null;
let renderer: THREE.WebGLRenderer | null = null;
let envMap: THREE.Texture | null = null;
let resizeObserver: ResizeObserver | null = null;

let currentModel: THREE.Group | null = null;
let waveformPin: WaveformPin | null = null;

let modelBounds = new THREE.Box3();
let modelSize = new THREE.Vector3(1, 1, 1);
let modelRadius = 1;
const modelBasePosition = new THREE.Vector3();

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

function disposeWaveformPin() {
	if (!waveformPin) return;
	if (currentModel) {
		currentModel.remove(waveformPin.group);
	}
	waveformPin.dot.geometry.dispose();
	(waveformPin.dot.material as THREE.Material).dispose();
	for (const ring of waveformPin.rings) {
		ring.geometry.dispose();
		(ring.material as THREE.Material).dispose();
	}
	waveformPin = null;
}

/** Creates the exact organic 7-ring pulsing `#8470ff` waveform spot used in `model-viewer.vue`. */
function createWaveformPin(localPosition: THREE.Vector3, maxRadius: number): WaveformPin {
	const group = new THREE.Group();
	group.position.copy(localPosition);

	const dot = new THREE.Mesh(
		new THREE.SphereGeometry(maxRadius * 0.042, 20, 20),
		new THREE.MeshBasicMaterial({
			color: "#8470ff",
			depthTest: false,
			toneMapped: false,
		}),
	);
	dot.renderOrder = 20;
	group.add(dot);

	const seed = 1.37;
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
		group,
		rings,
		dot,
		speed: 0.42,
		maxRadius,
	};
}

/**
 * Projects `(props.lat, props.lng)` onto the centered `austria_map.glb` front surface via Web
 * Mercator bounds + front-face raycasting and anchors the waveform pin in model space.
 */
function updatePinPosition() {
	if (!currentModel) return;

	const prevRotation = currentModel.rotation.clone();
	const prevPosition = currentModel.position.clone();

	// Temporarily align to resting neutral pose for exact orthogonal front-face projection
	currentModel.rotation.set(0, 0, 0);
	currentModel.position.copy(modelBasePosition);
	currentModel.updateMatrixWorld(true);

	const { u, v } = projectAustriaLatLng(props.lat, props.lng);
	const targetX = modelBounds.min.x + u * modelSize.x;
	const targetY = modelBounds.min.y + v * modelSize.y;
	const surfaceOffset = modelRadius * 0.008;

	const meshes: THREE.Mesh[] = [];
	currentModel.traverse((child) => {
		if (child instanceof THREE.Mesh) {
			meshes.push(child);
		}
	});

	raycaster.set(
		new THREE.Vector3(targetX, targetY, modelBounds.max.z + modelSize.z * 2 + 1),
		new THREE.Vector3(0, 0, -1),
	);

	const hits = raycaster.intersectObjects(meshes, false);
	const worldPoint =
		hits.length > 0
			? hits[0]!.point.clone().add(new THREE.Vector3(0, 0, surfaceOffset))
			: new THREE.Vector3(targetX, targetY, modelBounds.max.z + surfaceOffset);

	const localPoint = currentModel.worldToLocal(worldPoint);

	if (waveformPin) {
		waveformPin.group.position.copy(localPoint);
	} else {
		waveformPin = createWaveformPin(localPoint, modelRadius * 0.28);
		currentModel.add(waveformPin.group);
	}

	// Restore current floating & hover pose synchronously before next paint
	currentModel.rotation.copy(prevRotation);
	currentModel.position.copy(prevPosition);
	currentModel.updateMatrixWorld(true);
}

function animateWaveformPin(elapsedTime: number) {
	if (!waveformPin) return;
	const duration = 3;

	for (const ring of waveformPin.rings) {
		const ringPhase = (ring.userData.phase as number | undefined) ?? 0;
		const phase = ((elapsedTime * waveformPin.speed) / duration + ringPhase) % 1;
		const radius = waveformPin.maxRadius * (0.08 + phase * 0.48);
		ring.scale.setScalar(radius);

		const fadeIn = THREE.MathUtils.smoothstep(phase, 0, 0.08);
		const fadeOut = 1 - THREE.MathUtils.smoothstep(phase, 0.72, 1);
		const material = ring.material as THREE.LineBasicMaterial;
		material.opacity = fadeIn * fadeOut * 0.9;
	}
}

function loadAustriaModel() {
	isLoading.value = true;
	const url = `/assets/models/${props.modelName}.glb`;

	loader.load(
		url,
		(gltf) => {
			if (!scene) return;

			disposeWaveformPin();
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
			updatePinPosition();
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
	() => [props.lat, props.lng],
	() => {
		updatePinPosition();
	},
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
		}

		animateWaveformPin(clock.elapsedTime);

		if (scene && camera && renderer) {
			renderer.render(scene, camera);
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

	disposeWaveformPin();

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
		class="relative w-full border border-[#252923]/20 bg-[#E5E7E7]/65 backdrop-blur-md transition-opacity duration-500"
	>
		<!-- Top Architectural Metadata Bar -->
		<div
			class="flex flex-wrap items-center justify-between gap-2 border-b border-[#252923]/15 px-4 py-2.5 font-serif text-[10px] tracking-[0.2em] sm:px-5"
		>
			<div class="flex items-center gap-2.5">
				<span class="inline-block size-2 rounded-full bg-[#8470ff]" />
				<span class="font-semibold uppercase text-[#252923]">
					{{ label ? `STANDORT · ${label}` : "STANDORT IN ÖSTERREICH" }}
				</span>
				<span v-if="sublabel" class="hidden text-[#252923]/60 sm:inline"> / {{ sublabel }} </span>
			</div>

			<div class="flex items-center gap-2.5 font-mono text-[10px] text-[#252923]/75">
				<span class="tabular-nums">{{ formattedCoords }}</span>
				<span
					v-if="isMock"
					class="border border-[#8470ff]/45 bg-[#8470ff]/10 px-1.5 py-0.5 font-serif text-[9px] font-semibold tracking-[0.16em] text-[#8470ff]"
				>
					MOCK
				</span>
			</div>
		</div>

		<!-- Interactive 3D Austria GLB Canvas -->
		<div class="relative h-60 w-full sm:h-72 md:h-80">
			<canvas ref="canvasRef" class="block h-full w-full cursor-grab active:cursor-grabbing" />

			<div
				v-if="isLoading"
				class="pointer-events-none absolute inset-0 flex items-center justify-center font-serif text-[11px] tracking-[0.22em] text-[#252923]/60"
			>
				KARTE WIRD GELADEN …
			</div>
		</div>
	</div>
</template>
