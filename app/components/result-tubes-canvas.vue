<script setup lang="ts">
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";

import { InfiniteSnakeTube } from "@/lib/infinite-snake-tube";

const props = withDefaults(
	defineProps<{
		phase?: "intro" | "ready";
		scrollProgress?: number;
		scrollVelocity?: number;
	}>(),
	{
		phase: "intro",
		scrollProgress: 0,
		scrollVelocity: 0,
	},
);

const canvasRef = ref<HTMLCanvasElement | null>(null);

let scene: THREE.Scene | null = null;
let camera: THREE.PerspectiveCamera | null = null;
let renderer: THREE.WebGLRenderer | null = null;
let envMap: THREE.Texture | null = null;
let resizeObserver: ResizeObserver | null = null;

let primaryTube: InfiniteSnakeTube | null = null;
let secondaryTube: InfiniteSnakeTube | null = null;

let animationId = 0;
let targetMouseX = 0;
let targetMouseY = 0;
let smoothScrollProgress = 0;
let smoothSpeedMultiplier = 1.25;

const baseCameraZ = 7;
const clock = new THREE.Clock();

function resize() {
	if (!canvasRef.value || !renderer || !camera) return;

	const { width, height } = canvasRef.value.getBoundingClientRect();
	if (width <= 0 || height <= 0) return;

	camera.aspect = width / height;
	camera.updateProjectionMatrix();

	renderer.setSize(width, height, false);
	primaryTube?.updateViewport();
	secondaryTube?.updateViewport();
}

function onPointerMove(event: PointerEvent) {
	if (window.innerWidth <= 0 || window.innerHeight <= 0) return;
	targetMouseX = (event.clientX / window.innerWidth) * 2 - 1;
	targetMouseY = (event.clientY / window.innerHeight) * 2 - 1;
}

function prewarmTube(tube: InfiniteSnakeTube, seconds: number) {
	const step = 0.04;
	const iterations = Math.floor(seconds / step);
	for (let i = 0; i < iterations; i++) {
		tube.update(step);
	}
}

onMounted(() => {
	if (!canvasRef.value) return;

	scene = new THREE.Scene();
	scene.background = new THREE.Color("#E5E7E7");

	camera = new THREE.PerspectiveCamera(50, 1, 0.01, 1000);
	camera.position.set(0, 0, baseCameraZ);

	// Match the exact studio lighting setup from model-viewer.vue so the tubes keep identical visual appeal
	const ambientLight = new THREE.AmbientLight(0xffffff, 0.6);
	scene.add(ambientLight);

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

	// Primary wide-angle infinite snake tube (identical look & thickness to the hero viewer)
	primaryTube = new InfiniteSnakeTube(camera, {
		color: "#8470ff",
		roughness: 0.35,
		metalness: 0.15,
		renderOrder: 5,
		depthOffsetRatio: 0.65,
		radiusReferenceRatio: 0.045,
		speedHeightRatio: 0.25,
		lengthDiagonalRatio: 2.25,
		tubularSegments: 320,
	});
	prewarmTube(primaryTube, 2.8);
	scene.add(primaryTube.mesh);

	// Deeper companion tube entering from the opposite corner for layered 3D parallax during scrolling
	secondaryTube = new InfiniteSnakeTube(camera, {
		color: "#8470ff",
		roughness: 0.38,
		metalness: 0.15,
		renderOrder: 4,
		depthOffsetRatio: 1.05,
		radiusReferenceRatio: 0.032,
		speedHeightRatio: 0.19,
		lengthDiagonalRatio: 1.8,
		tubularSegments: 240,
	});
	secondaryTube.mesh.rotation.z = Math.PI;
	prewarmTube(secondaryTube, 6.2);
	scene.add(secondaryTube.mesh);

	resizeObserver = new ResizeObserver(resize);
	resizeObserver.observe(canvasRef.value);
	window.addEventListener("pointermove", onPointerMove, { passive: true });

	function tick() {
		const rawDelta = Math.min(clock.getDelta(), 0.05);

		if (camera && scene && renderer) {
			smoothScrollProgress = THREE.MathUtils.lerp(smoothScrollProgress, props.scrollProgress, 0.07);

			// Subtle zoom-in as the intro gives way to the twin overview, plus scroll-driven parallax
			const phaseTargetZ = props.phase === "intro" ? baseCameraZ + 0.55 : baseCameraZ - 0.15;
			const scrollDepthWave = Math.sin(smoothScrollProgress * Math.PI * 2) * 0.24;
			camera.position.z = THREE.MathUtils.lerp(
				camera.position.z,
				phaseTargetZ + scrollDepthWave,
				0.045,
			);

			const targetCamY = (0.5 - smoothScrollProgress) * 0.7 - targetMouseY * 0.16;
			const targetCamX = targetMouseX * 0.22;
			camera.position.y = THREE.MathUtils.lerp(camera.position.y, targetCamY, 0.05);
			camera.position.x = THREE.MathUtils.lerp(camera.position.x, targetCamX, 0.05);

			camera.rotation.y = THREE.MathUtils.lerp(camera.rotation.y, -targetMouseX * 0.025, 0.05);
			camera.rotation.x = THREE.MathUtils.lerp(
				camera.rotation.x,
				-targetMouseY * 0.02 + (smoothScrollProgress - 0.5) * 0.04,
				0.05,
			);

			// Couple Lenis scroll velocity gently into tube motion so scrolling energizes the scene
			const velocityBoost = Math.min(Math.abs(props.scrollVelocity) * 0.016, 1.35);
			const targetSpeed = (props.phase === "intro" ? 1.25 : 1) + velocityBoost;
			smoothSpeedMultiplier = THREE.MathUtils.lerp(smoothSpeedMultiplier, targetSpeed, 0.08);

			const tubeDelta = rawDelta * smoothSpeedMultiplier;
			primaryTube?.update(tubeDelta);
			secondaryTube?.update(tubeDelta);

			renderer.render(scene, camera);
		}

		animationId = requestAnimationFrame(tick);
	}

	tick();
});

onBeforeUnmount(() => {
	cancelAnimationFrame(animationId);
	resizeObserver?.disconnect();
	window.removeEventListener("pointermove", onPointerMove);

	if (primaryTube && scene) {
		scene.remove(primaryTube.mesh);
		primaryTube.dispose();
		primaryTube = null;
	}

	if (secondaryTube && scene) {
		scene.remove(secondaryTube.mesh);
		secondaryTube.dispose();
		secondaryTube = null;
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
	<canvas ref="canvasRef" class="block h-full w-full" />
</template>
