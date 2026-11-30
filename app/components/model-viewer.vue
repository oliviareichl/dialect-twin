<script setup lang="ts">
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

const props = defineProps<{
	modelName: string;
}>();

const materialPresets = {
	glossy: {
		color: "#c0c8d8",
		roughness: 0.1,
		metalness: 0.35,
	},
	matte: {
		color: "#e5e7eb",
		roughness: 0.85,
		metalness: 0,
	},
	metallic: {
		color: "#c0c8d8",
		roughness: 0.25,
		metalness: 0.9,
	},
};

const canvasRef = ref<HTMLCanvasElement | null>(null);
const isLoading = ref(true);

let scene: THREE.Scene;
let camera: THREE.PerspectiveCamera;
let renderer: THREE.WebGLRenderer;

let currentModel: THREE.Group | null = null;
let animationId = 0;
let initialized = false;

let floatingTime = 0;
const floatingSpeed = 0.75;
let floatingAmplitude = 0.15;

const baseRotationX = 0;
const baseRotationY = 0;

let targetRotationX = 0;
let targetRotationY = 0;

const hoverIntensity = 0.12;
const hoverSmoothness = 0.06;

const clock = new THREE.Clock();

let modelBasePosition = new THREE.Vector3();

const loader = new GLTFLoader();
loader.setMeshoptDecoder(MeshoptDecoder);

function resize() {
	if (!canvasRef.value || !renderer || !camera) return;

	const { width, height } = canvasRef.value.getBoundingClientRect();

	if (width <= 0 || height <= 0) return;

	camera.aspect = width / height;
	camera.updateProjectionMatrix();

	renderer.setSize(width, height, false);
}

function loadModel(modelName: string) {
	isLoading.value = true;

	const url = `/assets/models/${modelName}.glb`;

	loader.load(
		url,
		(gltf) => {
			console.log("GLTF successfully loaded:", gltf);

			if (currentModel) {
				scene.remove(currentModel);
			}

			const model = gltf.scene;

			model.scale.set(1.5, 1.5, 1.5); // Adjust scale if necessary
			model.rotation.set(baseRotationX, baseRotationY, 0);
			applyMaterialPreset(model, "glossy");

			// Calculate model bounds
			const box = new THREE.Box3().setFromObject(model);
			const center = box.getCenter(new THREE.Vector3());

			// Center model
			model.position.sub(center);
			modelBasePosition.copy(model.position);

			// Calculate dimensions
			const sphere = box.getBoundingSphere(new THREE.Sphere());
			const radius = Math.max(sphere.radius, 0.01);

			floatingAmplitude = radius * 0.03;

			// Calculate appropriate camera distance
			// Calculate camera distance to fill most of the canvas
			const fov = THREE.MathUtils.degToRad(camera.fov);
			const distance = (radius / Math.sin(fov / 2)) * 0.6;

			camera.position.set(0, radius * 0.01, distance);

			camera.near = Math.max(radius / 1000, 0.001);
			camera.far = distance + radius * 10;
			camera.updateProjectionMatrix();

			scene.add(model);
			currentModel = model;

			isLoading.value = false;
		},
		(progress) => {
			if (progress.total > 0) {
				console.log(`Loading: ${Math.round((progress.loaded / progress.total) * 100)}%`);
			}
		},
		(error) => {
			console.error("GLTF loading error:", error);
			isLoading.value = false;
		},
	);
}

onMounted(() => {
	if (!canvasRef.value) return;

	canvasRef.value.addEventListener("mousemove", onMouseMove);
	canvasRef.value.addEventListener("mouseleave", onMouseLeave);

	// Scene
	scene = new THREE.Scene();
	scene.background = new THREE.Color("#E5E7E7");

	// Camera
	camera = new THREE.PerspectiveCamera(50, 1, 0.01, 1000);

	// Lighting
	// Lighting

	// Soft ambient fill
	const ambientLight = new THREE.AmbientLight(0xffffff, 0.6);
	scene.add(ambientLight);

	// Main directional light (top/front)
	const keyLight = new THREE.DirectionalLight(0xffffff, 4);
	keyLight.position.set(5, 8, 6);
	scene.add(keyLight);

	// Secondary fill light (opposite side)
	const fillLight = new THREE.DirectionalLight(0xffffff, 2);
	fillLight.position.set(-5, 3, 4);
	scene.add(fillLight);

	// Rim light (back/side)
	const rimLight = new THREE.DirectionalLight(0xffffff, 5);
	rimLight.position.set(-3, 5, -6);
	scene.add(rimLight);
	// Renderer
	renderer = new THREE.WebGLRenderer({
		canvas: canvasRef.value,
		antialias: true,
	});

	// Studio environment reflections
	const pmremGenerator = new THREE.PMREMGenerator(renderer);

	const environment = new RoomEnvironment();
	const envMap = pmremGenerator.fromScene(environment).texture;

	scene.environment = envMap;
	scene.environmentIntensity = 2;

	environment.dispose();
	pmremGenerator.dispose();

	renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

	// Initialize dimensions
	resize();
	window.addEventListener("resize", resize);

	initialized = true;

	// Animation loop
	function tick() {
		const deltaTime = clock.getDelta();

		floatingTime += deltaTime * floatingSpeed;

		if (currentModel) {
			currentModel.rotation.x = THREE.MathUtils.lerp(
				currentModel.rotation.x,
				baseRotationX + targetRotationX,
				hoverSmoothness,
			);

			currentModel.rotation.y = THREE.MathUtils.lerp(
				currentModel.rotation.y,
				baseRotationY + targetRotationY,
				hoverSmoothness,
			);

			currentModel.position.y = modelBasePosition.y + Math.sin(floatingTime) * floatingAmplitude;
		}

		console.log(currentModel?.position.y, floatingAmplitude);

		renderer.render(scene, camera);

		animationId = requestAnimationFrame(tick);
	}

	tick();

	// Load only AFTER everything is initialized
	loadModel(props.modelName);
});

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

function applyMaterialPreset(model: THREE.Group, preset: keyof typeof materialPresets) {
	const settings = materialPresets[preset];

	model.traverse((child) => {
		if (!(child instanceof THREE.Mesh)) return;

		const materials = Array.isArray(child.material) ? child.material : [child.material];

		materials.forEach((material) => {
			if (material instanceof THREE.MeshStandardMaterial) {
				material.color.set(settings.color);
				material.roughness = settings.roughness;
				material.metalness = settings.metalness;
			}
		});
	});
}

watch(
	() => props.modelName,
	(newName) => {
		if (initialized) {
			loadModel(newName);
		}
	},
);

onBeforeUnmount(() => {
	initialized = false;
	canvasRef.value?.removeEventListener("mousemove", onMouseMove);
	canvasRef.value?.removeEventListener("mouseleave", onMouseLeave);

	cancelAnimationFrame(animationId);
	window.removeEventListener("resize", resize);

	if (currentModel) {
		scene.remove(currentModel);

		currentModel.traverse((object) => {
			if (object instanceof THREE.Mesh) {
				object.geometry.dispose();

				const materials = Array.isArray(object.material) ? object.material : [object.material];

				materials.forEach((material) => material.dispose());
			}
		});
	}

	renderer?.dispose();
});
</script>

<template>
	<canvas ref="canvasRef" class="absolute inset-0 h-full w-full" />
</template>
