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
let planeWidth = 4.8;
let planeHeight = 3.2;
let animationId = 0;
let resizeObserver: ResizeObserver;
let initialized = false;

let floatingTime = 0;
const floatingSpeed = 1.5;
const floatingAmplitude = 0.1;

const baseRotationX = -0.12;
const baseRotationY = -0.15;
const baseRotationZ = -0.035;

let targetRotationX = 0;
let targetRotationY = 0;

const hoverIntensity = 0.12;
const hoverSmoothness = 0.06;

const baseCameraZ = 7;
const clock = new THREE.Clock();

let basePosition = new THREE.Vector3();

const loader = new THREE.TextureLoader();
loader.setCrossOrigin("anonymous");

function fitCameraToPlane() {
	if (!camera) return;

	const vFov = THREE.MathUtils.degToRad(camera.fov);
	const halfTanFov = Math.tan(vFov / 2);
	const aspect = Math.max(camera.aspect, 0.25);

	// Account for 3D tilt, hover range, slight Z-roll, and vertical floating motion
	const maxTiltY = Math.abs(baseRotationY) + hoverIntensity;
	const maxTiltX = Math.abs(baseRotationX) + hoverIntensity;
	const maxDepth =
		Math.sin(maxTiltY) * (planeWidth * 0.5) + Math.sin(maxTiltX) * (planeHeight * 0.5);

	const fitWidth =
		(planeWidth * Math.cos(Math.abs(baseRotationZ)) +
			planeHeight * Math.sin(Math.abs(baseRotationZ))) *
		1.12;
	const fitHeight =
		(planeHeight * Math.cos(Math.abs(baseRotationZ)) +
			planeWidth * Math.sin(Math.abs(baseRotationZ)) +
			floatingAmplitude * 2) *
		1.14;

	const distY = fitHeight / (2 * halfTanFov) + maxDepth;
	const distX = fitWidth / (2 * halfTanFov * aspect) + maxDepth;

	camera.position.set(0, 0, Math.max(baseCameraZ, distY, distX));
	camera.updateProjectionMatrix();
}

function resize() {
	if (!canvasRef.value || !renderer || !camera) return;

	const { width, height } = canvasRef.value.getBoundingClientRect();

	if (width <= 0 || height <= 0) return;

	camera.aspect = width / height;
	fitCameraToPlane();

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

			planeHeight = 3.2;
			planeWidth = planeHeight * imageAspect;

			plane.geometry.dispose();

			plane.geometry = new THREE.PlaneGeometry(planeWidth, planeHeight);

			const material = plane.material as THREE.MeshBasicMaterial;

			const previousTexture = material.map;

			material.map = texture;
			material.color.set(0xffffff);
			material.needsUpdate = true;

			plane.visible = true;
			fitCameraToPlane();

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
	camera.position.set(0, 0, baseCameraZ);

	const geometry = new THREE.PlaneGeometry(planeWidth, planeHeight);

	const material = new THREE.MeshBasicMaterial({
		color: 0xffffff,
		side: THREE.DoubleSide,
	});

	plane = new THREE.Mesh(geometry, material);
	plane.visible = false;

	plane.rotation.set(baseRotationX, baseRotationY, baseRotationZ);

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
