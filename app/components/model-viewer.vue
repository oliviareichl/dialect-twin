<script setup lang="ts">
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

import { InfiniteSnakeTube } from "@/lib/infinite-snake-tube";

const props = defineProps<{
	modelName: string;
}>();

let snakeTube: InfiniteSnakeTube | null = null;

interface DataSpot {
	group: THREE.Group;
	rings: THREE.LineLoop[];
	dot: THREE.Mesh;
	speed: number;
	offset: number;
	maxRadius: number;
}

let dataSpots: DataSpot[] = [];
let spotsGroup: THREE.Group | null = null;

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
let resizeObserver: ResizeObserver | null = null;
let initialized = false;

let modelRadius = 1;
const modelSize = new THREE.Vector3(1, 1, 1);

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

function fitCameraToModel() {
	if (!camera || !currentModel) return;

	const vFov = THREE.MathUtils.degToRad(camera.fov);
	const halfTanV = Math.tan(vFov / 2);
	const aspect = Math.max(camera.aspect, 0.25);

	// Preserve original dramatic desktop framing while ensuring the full width fits on portrait mobile
	const desktopDistance = (modelRadius / Math.sin(vFov / 2)) * 0.6;
	const horizontalMargin = aspect < 1.15 ? 1.26 : 1.08;
	const horizontalFitDistance =
		(modelSize.x * horizontalMargin) / (2 * halfTanV * aspect) + modelSize.z * 0.5;
	const distance = Math.max(desktopDistance, horizontalFitDistance);

	camera.position.set(0, modelRadius * 0.01, distance);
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
	snakeTube?.updateViewport();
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
			box.getSize(modelSize);
			modelRadius = Math.max(sphere.radius, 0.01);

			floatingAmplitude = modelRadius * 0.03;

			scene.add(model);
			currentModel = model;

			fitCameraToModel();

			isLoading.value = false;
			generateDataSpots(model, 5);
			createBackgroundTubes();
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
	resizeObserver = new ResizeObserver(resize);
	resizeObserver.observe(canvasRef.value);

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

		animateDrawing(deltaTime);
		animateDataSpots(clock.elapsedTime);

		renderer.render(scene, camera);

		animationId = requestAnimationFrame(tick);
	}

	tick();

	// Load only AFTER everything is initialized
	loadModel(props.modelName);
});

function createBackgroundTubes() {
	if (snakeTube) {
		scene.remove(snakeTube.mesh);
		snakeTube.dispose();
		snakeTube = null;
	}

	// Preserves the original tube material, depth plane, and thickness while
	// weaving infinitely across the entire viewport in wide sweeping angles.
	snakeTube = new InfiniteSnakeTube(camera, {
		color: "#8470ff",
		roughness: 0.35,
		metalness: 0.15,
		renderOrder: 5,
	});

	scene.add(snakeTube.mesh);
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

function createDataSpot(position: THREE.Vector3, maxRadius: number): DataSpot {
	const group = new THREE.Group();
	group.position.copy(position);

	const rings: THREE.LineLoop[] = [];

	// Small center dot
	const dot = new THREE.Mesh(
		new THREE.SphereGeometry(maxRadius * 0.035, 20, 20),
		new THREE.MeshBasicMaterial({
			color: "#8470ff",
			depthTest: false,
			toneMapped: false,
		}),
	);

	dot.renderOrder = 20;
	group.add(dot);

	// Organic contour shape
	const seed = Math.random() * Math.PI * 2;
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

	// Seven concentric contour outlines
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
		speed: 0.4,
		offset: Math.random(),
		maxRadius,
	};
}

function generateDataSpots(model: THREE.Group, count = 6) {
	if (spotsGroup) {
		model.remove(spotsGroup);
	}

	spotsGroup = new THREE.Group();
	dataSpots = [];

	model.updateMatrixWorld(true);

	const box = new THREE.Box3().setFromObject(model);
	const sphere = box.getBoundingSphere(new THREE.Sphere());

	const meshes: THREE.Mesh[] = [];

	model.traverse((child) => {
		if (child instanceof THREE.Mesh && child.geometry.attributes.position) {
			meshes.push(child);
		}
	});

	if (!meshes.length) return;

	// Keep track of occupied areas
	const placedSpots: {
		position: THREE.Vector3;
		radius: number;
	}[] = [];

	const bigRadius = sphere.radius * 0.22;
	const smallRadius = sphere.radius * 0.11;

	function getRandomSurfacePoint(): {
		position: THREE.Vector3;
		normal: THREE.Vector3;
	} | null {
		const mesh = meshes[Math.floor(Math.random() * meshes.length)];

		const geometry = mesh!.geometry;
		const positions = geometry.attributes.position;
		const index = geometry.index;

		const triangleCount = index ? index.count / 3 : positions!.count / 3;

		if (triangleCount === 0) return null;

		const triangle = Math.floor(Math.random() * triangleCount);

		const ia = index ? index.getX(triangle * 3) : triangle * 3;

		const ib = index ? index.getX(triangle * 3 + 1) : triangle * 3 + 1;

		const ic = index ? index.getX(triangle * 3 + 2) : triangle * 3 + 2;

		const a = new THREE.Vector3().fromBufferAttribute(positions!, ia);

		const b = new THREE.Vector3().fromBufferAttribute(positions!, ib);

		const c = new THREE.Vector3().fromBufferAttribute(positions!, ic);

		let u = Math.random();
		let v = Math.random();

		if (u + v > 1) {
			u = 1 - u;
			v = 1 - v;
		}

		const localPoint = a
			.clone()
			.multiplyScalar(1 - u - v)
			.add(b.clone().multiplyScalar(u))
			.add(c.clone().multiplyScalar(v));

		mesh!.updateWorldMatrix(true, false);

		const worldPoint = mesh!.localToWorld(localPoint.clone());

		const modelPoint = model.worldToLocal(worldPoint.clone());

		const normal = new THREE.Vector3()
			.subVectors(b, a)
			.cross(new THREE.Vector3().subVectors(c, a))
			.normalize();

		const normalMatrix = new THREE.Matrix3().getNormalMatrix(mesh!.matrixWorld);

		normal.applyMatrix3(normalMatrix).normalize();

		modelPoint.add(normal.clone().multiplyScalar(sphere.radius * 0.003));

		return {
			position: modelPoint,
			normal,
		};
	}

	// Create large wave first, then smaller ones
	for (let i = 0; i < count; i++) {
		const isBig = i === 0;

		const spotRadius = isBig ? bigRadius : smallRadius + Math.random() * (bigRadius - smallRadius);

		// Conservative footprint including organic shape variation
		const collisionRadius = spotRadius * 0.78;

		let accepted = false;

		// Try random surface positions until a free area is found
		for (let attempt = 0; attempt < 1000; attempt++) {
			const candidate = getRandomSurfacePoint();

			if (!candidate) continue;

			const overlaps = placedSpots.some((existing) => {
				const distance = candidate.position.distanceTo(existing.position);

				const minDistance = collisionRadius + existing.radius + sphere.radius * 0.015;

				return distance < minDistance;
			});

			if (overlaps) continue;

			const spot = createDataSpot(candidate.position, spotRadius);

			spotsGroup!.add(spot.group);
			dataSpots.push(spot);

			placedSpots.push({
				position: candidate.position.clone(),
				radius: collisionRadius,
			});

			accepted = true;
			break;
		}

		if (!accepted) {
			console.warn(`Could not place data spot ${i + 1} without overlap`);
		}
	}

	model.add(spotsGroup);

	console.log("Data spots created:", dataSpots.length);
}

function animateDataSpots(time: number) {
	const DURATION = 3;

	dataSpots.forEach((spot) => {
		spot.rings.forEach((ring) => {
			const phase = ((time * spot.speed) / DURATION + ring.userData.phase + spot.offset) % 1;

			// Expand outward
			const radius = spot.maxRadius * (0.08 + phase * 0.45);

			ring.scale.setScalar(radius);

			// Fade in
			const fadeIn = THREE.MathUtils.smoothstep(phase, 0, 0.08);

			// Fade out
			const fadeOut = 1 - THREE.MathUtils.smoothstep(phase, 0.72, 1);

			const material = ring.material as THREE.LineBasicMaterial;

			material.opacity = fadeIn * fadeOut * 0.85;
		});
	});
}

function animateDrawing(deltaTime: number) {
	snakeTube?.update(deltaTime);
}

onBeforeUnmount(() => {
	initialized = false;
	canvasRef.value?.removeEventListener("mousemove", onMouseMove);
	canvasRef.value?.removeEventListener("mouseleave", onMouseLeave);

	cancelAnimationFrame(animationId);
	window.removeEventListener("resize", resize);
	resizeObserver?.disconnect();
	resizeObserver = null;

	if (snakeTube) {
		scene.remove(snakeTube.mesh);
		snakeTube.dispose();
		snakeTube = null;
	}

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
