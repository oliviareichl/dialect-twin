<script setup lang="ts">
import * as THREE from "three";

const props = defineProps<{
	src: string;
}>();

const canvasRef = ref<HTMLCanvasElement | null>(null);

let scene: THREE.Scene;
let camera: THREE.PerspectiveCamera;
let renderer: THREE.WebGLRenderer;

let plane: THREE.Mesh | null = null;
let animationId = 0;
let resizeObserver: ResizeObserver;
let initialized = false;

let floatingTime = 0;
const floatingSpeed = 1.5;
let floatingAmplitude = 0.1;

const baseRotationX = -0.12;
const baseRotationY = -0.15;

let targetRotationX = 0;
let targetRotationY = 0;

const hoverIntensity = 0.12;
const hoverSmoothness = 0.06;

const clock = new THREE.Clock();

let basePosition = new THREE.Vector3();

const loader = new THREE.TextureLoader();
loader.setCrossOrigin("anonymous");

function resize() {
	if (!canvasRef.value || !renderer || !camera) return;

	const { width, height } = canvasRef.value.getBoundingClientRect();

	if (width <= 0 || height <= 0) return;

	camera.aspect = width / height;
	camera.updateProjectionMatrix();

	renderer.setSize(width, height, false);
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

function loadImage(src: string) {
	if (!src || !plane || !renderer) return;

	loader.load(
		src,
		(texture) => {
			if (!plane || !initialized) {
				texture.dispose();
				return;
			}

			texture.colorSpace = THREE.SRGBColorSpace;
			texture.anisotropy = renderer.capabilities.getMaxAnisotropy();

			const image = texture.image as HTMLImageElement;

			const imageAspect = image.naturalWidth / image.naturalHeight;

			const planeHeight = 3.2;
			const planeWidth = planeHeight * imageAspect;

			plane.geometry.dispose();

			plane.geometry = new THREE.PlaneGeometry(planeWidth, planeHeight);

			const material = plane.material as THREE.MeshBasicMaterial;

			const previousTexture = material.map;

			material.map = texture;
			material.color.set(0xffffff);
			material.needsUpdate = true;

			previousTexture?.dispose();
		},
		undefined,
		(error) => {
			console.error("Could not load image:", src, error);
		},
	);
}

onMounted(() => {
	if (!canvasRef.value) return;

	scene = new THREE.Scene();

	camera = new THREE.PerspectiveCamera(40, 1, 0.1, 100);
	camera.position.set(0, 0, 7);

	const geometry = new THREE.PlaneGeometry(4.8, 3.2);

	const material = new THREE.MeshBasicMaterial({
		color: 0xffffff,
		side: THREE.DoubleSide,
	});

	plane = new THREE.Mesh(geometry, material);

	plane.rotation.set(baseRotationX, baseRotationY, -0.035);

	scene.add(plane);

	basePosition.copy(plane.position);

	renderer = new THREE.WebGLRenderer({
		canvas: canvasRef.value,
		antialias: true,
		alpha: true,
	});

	renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

	renderer.outputColorSpace = THREE.SRGBColorSpace;

	resize();

	resizeObserver = new ResizeObserver(resize);
	resizeObserver.observe(canvasRef.value);

	canvasRef.value.addEventListener("mousemove", onMouseMove);

	canvasRef.value.addEventListener("mouseleave", onMouseLeave);

	initialized = true;

	function tick() {
		const deltaTime = clock.getDelta();

		floatingTime += deltaTime * floatingSpeed;

		if (plane) {
			plane.rotation.x = THREE.MathUtils.lerp(
				plane.rotation.x,
				baseRotationX + targetRotationX,
				hoverSmoothness,
			);

			plane.rotation.y = THREE.MathUtils.lerp(
				plane.rotation.y,
				baseRotationY + targetRotationY,
				hoverSmoothness,
			);

			plane.position.y = basePosition.y + Math.sin(floatingTime) * floatingAmplitude;
		}

		renderer.render(scene, camera);

		animationId = requestAnimationFrame(tick);
	}

	tick();

	loadImage(props.src);
});

watch(
	() => props.src,
	(newSrc) => {
		if (initialized) {
			loadImage(newSrc);
		}
	},
);

onBeforeUnmount(() => {
	initialized = false;

	cancelAnimationFrame(animationId);

	resizeObserver?.disconnect();

	canvasRef.value?.removeEventListener("mousemove", onMouseMove);

	canvasRef.value?.removeEventListener("mouseleave", onMouseLeave);

	if (plane) {
		plane.geometry.dispose();

		const material = plane.material as THREE.MeshBasicMaterial;

		material.map?.dispose();
		material.dispose();

		scene.remove(plane);
	}

	renderer?.dispose();
});
</script>

<template>
	<canvas ref="canvasRef" class="block h-full w-full" />
</template>
