import * as THREE from "three";

interface SplineSegment {
	p0: THREE.Vector3;
	p1: THREE.Vector3;
	p2: THREE.Vector3;
	p3: THREE.Vector3;
	t1: number;
	t2: number;
	t3: number;
	startDist: number;
	length: number;
	cumLengths: Float32Array;
}

interface ScreenZone {
	col: number;
	row: number;
	lastVisitedStep: number;
}

interface CurveSample {
	position: THREE.Vector3;
	tangent: THREE.Vector3;
}

export interface InfiniteSnakeTubeOptions {
	color?: THREE.ColorRepresentation;
	roughness?: number;
	metalness?: number;
	renderOrder?: number;
	tubularSegments?: number;
	radialSegments?: number;
	capRings?: number;
	/** Tube travel speed as a fraction of visible viewport height per second. */
	speedHeightRatio?: number;
	/** Visible snake length as a fraction of the visible viewport diagonal. */
	lengthDiagonalRatio?: number;
	/** Depth multiplier behind origin relative to camera.position.z (default 0.65). */
	depthOffsetRatio?: number;
	/** Tube radius ratio matching the original model-viewer visual thickness. */
	radiusReferenceRatio?: number;
}

const ARC_SAMPLES = 32;
const MIN_CURVE_RAD = THREE.MathUtils.degToRad(20);
const MAX_TURN_RAD = THREE.MathUtils.degToRad(54);
const RECOVERY_MAX_TURN_RAD = THREE.MathUtils.degToRad(60);
const CANDIDATE_TURN_COUNT = 17;
const LOOKAHEAD_TURNS_D1 = [-MAX_TURN_RAD, -MAX_TURN_RAD * 0.55, MAX_TURN_RAD * 0.55, MAX_TURN_RAD];
const LOOKAHEAD_TURNS_D2 = [-MAX_TURN_RAD, -MIN_CURVE_RAD, MIN_CURVE_RAD, MAX_TURN_RAD];
const LOOKAHEAD_TURNS_D3 = [-MAX_TURN_RAD, MAX_TURN_RAD];
const Z_AXIS = new THREE.Vector3(0, 0, 1);

function wrapAngle(angle: number): number {
	let wrapped = angle;
	while (wrapped > Math.PI) wrapped -= Math.PI * 2;
	while (wrapped < -Math.PI) wrapped += Math.PI * 2;
	return wrapped;
}

function orientation2D(
	ax: number,
	ay: number,
	bx: number,
	by: number,
	cx: number,
	cy: number,
): number {
	return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
}

function segmentsIntersect2D(
	ax: number,
	ay: number,
	bx: number,
	by: number,
	cx: number,
	cy: number,
	dx: number,
	dy: number,
): boolean {
	const o1 = orientation2D(ax, ay, bx, by, cx, cy);
	const o2 = orientation2D(ax, ay, bx, by, dx, dy);
	const o3 = orientation2D(cx, cy, dx, dy, ax, ay);
	const o4 = orientation2D(cx, cy, dx, dy, bx, by);
	return o1 * o2 < 0 && o3 * o4 < 0;
}

function pointToSegmentDistanceSq2D(
	px: number,
	py: number,
	ax: number,
	ay: number,
	bx: number,
	by: number,
): number {
	const abx = bx - ax;
	const aby = by - ay;
	const lenSq = abx * abx + aby * aby;
	if (lenSq < 1e-8) {
		const dx = px - ax;
		const dy = py - ay;
		return dx * dx + dy * dy;
	}
	const t = THREE.MathUtils.clamp(((px - ax) * abx + (py - ay) * aby) / lenSq, 0, 1);
	const cx = ax + abx * t;
	const cy = ay + aby * t;
	const dx = px - cx;
	const dy = py - cy;
	return dx * dx + dy * dy;
}

function segmentToSegmentDistance2D(
	ax: number,
	ay: number,
	bx: number,
	by: number,
	cx: number,
	cy: number,
	dx: number,
	dy: number,
): number {
	if (segmentsIntersect2D(ax, ay, bx, by, cx, cy, dx, dy)) {
		return 0;
	}
	const d1 = pointToSegmentDistanceSq2D(ax, ay, cx, cy, dx, dy);
	const d2 = pointToSegmentDistanceSq2D(bx, by, cx, cy, dx, dy);
	const d3 = pointToSegmentDistanceSq2D(cx, cy, ax, ay, bx, by);
	const d4 = pointToSegmentDistanceSq2D(dx, dy, ax, ay, bx, by);
	return Math.sqrt(Math.min(d1, d2, d3, d4));
}

/**
 * Evaluates a centripetal Catmull-Rom segment (p1 -> p2) and its exact analytic tangent.
 * Centripetal parameterization guarantees zero cusps and zero loop overshoots.
 */
function evaluateCentripetalSegment(
	seg: SplineSegment,
	u: number,
	outPosition: THREE.Vector3,
	outTangent: THREE.Vector3,
): void {
	const { p0, p1, p2, p3, t1, t2, t3 } = seg;
	const t = t1 + u * (t2 - t1);

	const inv10 = 1 / t1;
	const inv21 = 1 / (t2 - t1);
	const inv32 = 1 / (t3 - t2);
	const inv20 = 1 / t2;
	const inv31 = 1 / (t3 - t1);

	const w10a = (t1 - t) * inv10;
	const w10b = t * inv10;
	const w21a = (t2 - t) * inv21;
	const w21b = (t - t1) * inv21;
	const w32a = (t3 - t) * inv32;
	const w32b = (t - t2) * inv32;

	const a1x = w10a * p0.x + w10b * p1.x;
	const a1y = w10a * p0.y + w10b * p1.y;
	const a1z = w10a * p0.z + w10b * p1.z;

	const a2x = w21a * p1.x + w21b * p2.x;
	const a2y = w21a * p1.y + w21b * p2.y;
	const a2z = w21a * p1.z + w21b * p2.z;

	const a3x = w32a * p2.x + w32b * p3.x;
	const a3y = w32a * p2.y + w32b * p3.y;
	const a3z = w32a * p2.z + w32b * p3.z;

	const da1x = (p1.x - p0.x) * inv10;
	const da1y = (p1.y - p0.y) * inv10;
	const da1z = (p1.z - p0.z) * inv10;

	const da2x = (p2.x - p1.x) * inv21;
	const da2y = (p2.y - p1.y) * inv21;
	const da2z = (p2.z - p1.z) * inv21;

	const da3x = (p3.x - p2.x) * inv32;
	const da3y = (p3.y - p2.y) * inv32;
	const da3z = (p3.z - p2.z) * inv32;

	const w20a = (t2 - t) * inv20;
	const w20b = t * inv20;
	const w31a = (t3 - t) * inv31;
	const w31b = (t - t1) * inv31;

	const b1x = w20a * a1x + w20b * a2x;
	const b1y = w20a * a1y + w20b * a2y;
	const b1z = w20a * a1z + w20b * a2z;

	const b2x = w31a * a2x + w31b * a3x;
	const b2y = w31a * a2y + w31b * a3y;
	const b2z = w31a * a2z + w31b * a3z;

	const db1x = (a2x - a1x) * inv20 + w20a * da1x + w20b * da2x;
	const db1y = (a2y - a1y) * inv20 + w20a * da1y + w20b * da2y;
	const db1z = (a2z - a1z) * inv20 + w20a * da1z + w20b * da2z;

	const db2x = (a3x - a2x) * inv31 + w31a * da2x + w31b * da3x;
	const db2y = (a3y - a2y) * inv31 + w31a * da2y + w31b * da3y;
	const db2z = (a3z - a2z) * inv31 + w31a * da2z + w31b * da3z;

	outPosition.set(w21a * b1x + w21b * b2x, w21a * b1y + w21b * b2y, w21a * b1z + w21b * b2z);

	outTangent.set(
		(b2x - b1x) * inv21 + w21a * db1x + w21b * db2x,
		(b2y - b1y) * inv21 + w21a * db1y + w21b * db2y,
		(b2z - b1z) * inv21 + w21a * db1z + w21b * db2z,
	);

	if (outTangent.lengthSq() > 1e-12) {
		outTangent.normalize();
	} else {
		outTangent.subVectors(p2, p1).normalize();
	}
}

function createSplineSegment(
	p0: THREE.Vector3,
	p1: THREE.Vector3,
	p2: THREE.Vector3,
	p3: THREE.Vector3,
	startDist: number,
): SplineSegment {
	const d01 = Math.max(p0.distanceTo(p1), 1e-4);
	const d12 = Math.max(p1.distanceTo(p2), 1e-4);
	const d23 = Math.max(p2.distanceTo(p3), 1e-4);

	const t1 = Math.sqrt(d01);
	const t2 = t1 + Math.sqrt(d12);
	const t3 = t2 + Math.sqrt(d23);

	const cumLengths = new Float32Array(ARC_SAMPLES + 1);
	const seg: SplineSegment = {
		p0: p0.clone(),
		p1: p1.clone(),
		p2: p2.clone(),
		p3: p3.clone(),
		t1,
		t2,
		t3,
		startDist,
		length: 0,
		cumLengths,
	};

	const prevPos = new THREE.Vector3();
	const currPos = new THREE.Vector3();
	const tmpTan = new THREE.Vector3();

	evaluateCentripetalSegment(seg, 0, prevPos, tmpTan);
	let total = 0;

	for (let i = 1; i <= ARC_SAMPLES; i++) {
		evaluateCentripetalSegment(seg, i / ARC_SAMPLES, currPos, tmpTan);
		total += prevPos.distanceTo(currPos);
		cumLengths[i] = total;
		prevPos.copy(currPos);
	}

	seg.length = Math.max(total, 1e-4);
	return seg;
}

/**
 * Infinite whole-screen 3D snake tube that weaves smoothly in wide sweeping angles across the
 * entire perspective viewport while keeping a pre-allocated zero-GC mesh.
 */
export class InfiniteSnakeTube {
	public readonly mesh: THREE.Mesh;

	private readonly camera: THREE.PerspectiveCamera;
	private readonly geometry: THREE.BufferGeometry;
	private readonly material: THREE.MeshStandardMaterial;
	private readonly positions: Float32Array;
	private readonly normals: Float32Array;

	private readonly tubularSegments: number;
	private readonly radialSegments: number;
	private readonly capRings: number;
	private readonly speedHeightRatio: number;
	private readonly lengthDiagonalRatio: number;
	private readonly depthOffsetRatio: number;
	private readonly radiusReferenceRatio: number;

	// Viewport metrics on the z = tubeZ plane
	private tubeZ = -1;
	private centerY = 0;
	private visibleWidth = 1;
	private visibleHeight = 1;
	private screenHalfX = 0.5;
	private screenHalfY = 0.5;
	private outerHalfX = 0.65;
	private outerHalfY = 0.65;
	private tubeRadius = 0.05;
	private baseStep = 0.35;
	private speed = 0.25;
	private targetSnakeLength = 3.5;
	private currentSnakeLength = 0;
	private hasReachedInitialLength = false;

	// Rolling infinite spline state
	private controlPoints: THREE.Vector3[] = [];
	private segments: SplineSegment[] = [];
	private headDistance = 0;
	private tailDistance = 0;

	// Wide-angle roaming & whole-screen coverage state
	private heading = 0;
	private prevTurn = 0;
	private cumulativeArcRad = 0;
	private arcDirection = -1;
	private arcStepsLeft = 3;
	private stepsInCurrentArc = 0;
	private offScreenSteps = 0;
	private stepCount = 0;
	private gridCols = 3;
	private gridRows = 2;
	private zones: ScreenZone[] = [];
	private targetAnchor = new THREE.Vector2();
	private stepsTowardTarget = 0;

	// Scratch vectors to avoid per-frame allocations
	private readonly sampleTmp: CurveSample = {
		position: new THREE.Vector3(),
		tangent: new THREE.Vector3(),
	};
	private readonly frameNormal = new THREE.Vector3();
	private readonly frameBinormal = new THREE.Vector3();
	private readonly cosAngles: Float32Array;
	private readonly sinAngles: Float32Array;

	constructor(camera: THREE.PerspectiveCamera, options: InfiniteSnakeTubeOptions = {}) {
		this.camera = camera;
		this.tubularSegments = options.tubularSegments ?? 320;
		this.radialSegments = options.radialSegments ?? 20;
		this.capRings = options.capRings ?? 6;
		this.speedHeightRatio = options.speedHeightRatio ?? 0.25;
		this.lengthDiagonalRatio = options.lengthDiagonalRatio ?? 2.25;
		this.depthOffsetRatio = options.depthOffsetRatio ?? 0.65;
		this.radiusReferenceRatio = options.radiusReferenceRatio ?? 0.045;

		this.cosAngles = new Float32Array(this.radialSegments + 1);
		this.sinAngles = new Float32Array(this.radialSegments + 1);
		for (let j = 0; j <= this.radialSegments; j++) {
			const theta = (j / this.radialSegments) * Math.PI * 2;
			this.cosAngles[j] = Math.cos(theta);
			this.sinAngles[j] = Math.sin(theta);
		}

		// Pre-allocate geometry: tail hemisphere + tube body + head hemisphere
		const totalRings = this.capRings + (this.tubularSegments + 1) + this.capRings;
		const vertsPerRing = this.radialSegments + 1;
		const totalVerts = totalRings * vertsPerRing;

		this.positions = new Float32Array(totalVerts * 3);
		this.normals = new Float32Array(totalVerts * 3);
		const uvs = new Float32Array(totalVerts * 2);

		for (let r = 0; r < totalRings; r++) {
			const u = r / (totalRings - 1);
			for (let j = 0; j < vertsPerRing; j++) {
				const idx = (r * vertsPerRing + j) * 2;
				uvs[idx] = u;
				uvs[idx + 1] = j / this.radialSegments;
			}
		}

		const quadCount = (totalRings - 1) * this.radialSegments;
		const indices = new Uint32Array(quadCount * 6);
		let ptr = 0;
		for (let r = 0; r < totalRings - 1; r++) {
			const rowA = r * vertsPerRing;
			const rowB = (r + 1) * vertsPerRing;
			for (let j = 0; j < this.radialSegments; j++) {
				const a = rowA + j;
				const b = rowB + j;
				const c = rowB + j + 1;
				const d = rowA + j + 1;

				// Outward CCW winding verified against frame (T, N, B)
				indices[ptr++] = a;
				indices[ptr++] = d;
				indices[ptr++] = b;

				indices[ptr++] = d;
				indices[ptr++] = c;
				indices[ptr++] = b;
			}
		}

		this.geometry = new THREE.BufferGeometry();
		const posAttr = new THREE.BufferAttribute(this.positions, 3);
		posAttr.setUsage(THREE.DynamicDrawUsage);
		const normAttr = new THREE.BufferAttribute(this.normals, 3);
		normAttr.setUsage(THREE.DynamicDrawUsage);

		this.geometry.setAttribute("position", posAttr);
		this.geometry.setAttribute("normal", normAttr);
		this.geometry.setAttribute("uv", new THREE.BufferAttribute(uvs, 2));
		this.geometry.setIndex(new THREE.BufferAttribute(indices, 1));

		this.material = new THREE.MeshStandardMaterial({
			color: options.color ?? "#8470ff",
			roughness: options.roughness ?? 0.35,
			metalness: options.metalness ?? 0.15,
		});

		this.mesh = new THREE.Mesh(this.geometry, this.material);
		this.mesh.renderOrder = options.renderOrder ?? 5;
		this.mesh.frustumCulled = false;
		this.mesh.visible = false;

		this.updateViewport();
		this.initializePath();
	}

	/**
	 * Recomputes full-screen frustum bounds and proportional tube metrics at the tube plane. Safe to
	 * call whenever the canvas resizes or the camera distance changes.
	 */
	public updateViewport(): void {
		const cameraZ = Math.max(this.camera.position.z, 0.1);
		this.tubeZ = -cameraZ * this.depthOffsetRatio;
		this.centerY = this.camera.position.y;

		const fovRad = THREE.MathUtils.degToRad(this.camera.fov);
		const halfTanFov = Math.tan(fovRad / 2);

		// True visible frustum dimensions on the z = tubeZ plane
		const depthFromCamera = cameraZ - this.tubeZ;
		this.visibleHeight = 2 * halfTanFov * depthFromCamera;
		this.visibleWidth = this.visibleHeight * Math.max(this.camera.aspect, 0.25);

		// Preserve the exact original visual tube thickness on screen
		const referenceHeight = 2 * halfTanFov * Math.abs(this.tubeZ);
		this.tubeRadius = referenceHeight * this.radiusReferenceRatio;

		this.screenHalfX = this.visibleWidth * 0.5;
		this.screenHalfY = this.visibleHeight * 0.5;

		const minScreenDim = Math.min(this.visibleWidth, this.visibleHeight);
		const maxScreenDim = Math.max(this.visibleWidth, this.visibleHeight);

		// Generous wide-angle step length for grand, broad sweeping arches without small wiggles
		this.baseStep = THREE.MathUtils.clamp(
			maxScreenDim * 0.23,
			minScreenDim * 0.31,
			minScreenDim * 0.36,
		);

		// Extend the roaming envelope moderately past all four viewport edges so wide arches can
		// glide cleanly out of the screen and loop smoothly back in without lingering off-frame.
		const offScreenMargin = this.baseStep * 0.55;
		this.outerHalfX = this.screenHalfX + offScreenMargin;
		this.outerHalfY = this.screenHalfY + offScreenMargin;

		this.speed = this.visibleHeight * this.speedHeightRatio;

		const diagonal = Math.hypot(this.visibleWidth, this.visibleHeight);
		this.targetSnakeLength = diagonal * this.lengthDiagonalRatio;

		const desiredCols = this.visibleWidth >= this.visibleHeight ? 3 : 2;
		const desiredRows = this.visibleWidth >= this.visibleHeight ? 2 : 3;
		if (this.zones.length === 0 || desiredCols !== this.gridCols || desiredRows !== this.gridRows) {
			this.gridCols = desiredCols;
			this.gridRows = desiredRows;
			this.rebuildZones();
		}
	}

	/** Advances the snake smoothly by `deltaTime` seconds and updates the 3D tube mesh in-place. */
	public update(deltaTime: number): void {
		const dt = Math.min(Math.max(deltaTime, 0), 0.05);
		if (dt <= 0) return;

		this.headDistance += this.speed * dt;

		// Smoothly grow from entry edge up to initial target length, then smoothly adapt on resize
		if (!this.hasReachedInitialLength) {
			this.currentSnakeLength = Math.min(this.headDistance, this.targetSnakeLength);
			if (this.currentSnakeLength >= this.targetSnakeLength) {
				this.hasReachedInitialLength = true;
			}
		} else {
			this.currentSnakeLength = THREE.MathUtils.lerp(
				this.currentSnakeLength,
				this.targetSnakeLength,
				Math.min(dt * 3, 1),
			);
		}

		const earliestDist = this.segments[0]?.startDist ?? 0;
		this.tailDistance = Math.max(earliestDist, this.headDistance - this.currentSnakeLength);

		// Keep enough committed spline length ahead of the head at all times
		this.ensurePathAhead();

		// Discard old segments far behind the tail and rebase distances for infinite runtime
		this.prunePathBehind();

		this.rebuildMeshGeometry();
	}

	/** Returns current spline/path diagnostics (useful for tests and inspection). */
	public getDiagnostics(): {
		controlPointCount: number;
		segmentCount: number;
		headDistance: number;
		tailDistance: number;
		visibleLength: number;
		tubeRadius: number;
		visibleWidth: number;
		visibleHeight: number;
		headPosition: THREE.Vector3;
	} {
		const headPos = new THREE.Vector3();
		const headTan = new THREE.Vector3();
		if (this.segments.length > 0 && this.headDistance > 0) {
			this.sampleAtDistance(this.headDistance, headPos, headTan);
		}
		return {
			controlPointCount: this.controlPoints.length,
			segmentCount: this.segments.length,
			headDistance: this.headDistance,
			tailDistance: this.tailDistance,
			visibleLength: this.headDistance - this.tailDistance,
			tubeRadius: this.tubeRadius,
			visibleWidth: this.visibleWidth,
			visibleHeight: this.visibleHeight,
			headPosition: headPos,
		};
	}

	public dispose(): void {
		this.geometry.dispose();
		this.material.dispose();
	}

	private rebuildZones(): void {
		this.zones = [];
		for (let row = 0; row < this.gridRows; row++) {
			for (let col = 0; col < this.gridCols; col++) {
				this.zones.push({
					col,
					row,
					lastVisitedStep: -100,
				});
			}
		}
		this.pickNextTargetZone(0, this.centerY);
	}

	private getZoneCenter(zone: ScreenZone): { x: number; y: number } {
		const cellW = (this.screenHalfX * 2) / this.gridCols;
		const cellH = (this.screenHalfY * 2) / this.gridRows;
		return {
			x: -this.screenHalfX + (zone.col + 0.5) * cellW,
			y: this.centerY - this.screenHalfY + (zone.row + 0.5) * cellH,
		};
	}

	private markZoneVisited(x: number, y: number): void {
		const normX = THREE.MathUtils.clamp((x + this.screenHalfX) / (this.screenHalfX * 2), 0, 0.999);
		const normY = THREE.MathUtils.clamp(
			(y - (this.centerY - this.screenHalfY)) / (this.screenHalfY * 2),
			0,
			0.999,
		);
		const col = Math.floor(normX * this.gridCols);
		const row = Math.floor(normY * this.gridRows);
		const idx = row * this.gridCols + col;
		const zone = this.zones[idx];
		if (zone) {
			zone.lastVisitedStep = this.stepCount;
		}
	}

	private pickNextTargetZone(fromX: number, fromY: number, forceInsideScreen = false): void {
		if (this.zones.length === 0) return;

		// Occasionally aim just past a screen edge so wide arches sweep smoothly off-screen and back in
		if (!forceInsideScreen && this.isInsideScreen(fromX, fromY) && Math.random() < 0.18) {
			const excursion = this.baseStep * 0.42;
			const edge = Math.floor(Math.random() * 4);
			if (edge === 0) {
				this.targetAnchor.set(
					(Math.random() - 0.5) * this.visibleWidth * 0.65,
					this.centerY + this.screenHalfY + excursion,
				);
			} else if (edge === 1) {
				this.targetAnchor.set(
					(Math.random() - 0.5) * this.visibleWidth * 0.65,
					this.centerY - this.screenHalfY - excursion,
				);
			} else if (edge === 2) {
				this.targetAnchor.set(
					this.screenHalfX + excursion,
					this.centerY + (Math.random() - 0.5) * this.visibleHeight * 0.65,
				);
			} else {
				this.targetAnchor.set(
					-this.screenHalfX - excursion,
					this.centerY + (Math.random() - 0.5) * this.visibleHeight * 0.65,
				);
			}
			this.stepsTowardTarget = 0;
			return;
		}

		// Choose among the least-recently-visited on-screen zones that are well separated from the head
		const minTargetDist = Math.min(this.screenHalfX, this.screenHalfY) * 0.7;
		let bestIdx = 0;
		let bestScore = -Infinity;

		for (let i = 0; i < this.zones.length; i++) {
			const zone = this.zones[i]!;
			const center = this.getZoneCenter(zone);
			const dist = Math.hypot(center.x - fromX, center.y - fromY);
			const recencyAge = this.stepCount - zone.lastVisitedStep;
			const distanceScore = dist >= minTargetDist ? 1.2 : dist / Math.max(minTargetDist, 1e-4);
			const score = recencyAge * 0.45 + distanceScore + Math.random() * 1.1;

			if (score > bestScore) {
				bestScore = score;
				bestIdx = i;
			}
		}

		const chosen = this.zones[bestIdx]!;
		const center = this.getZoneCenter(chosen);
		const cellW = (this.screenHalfX * 2) / this.gridCols;
		const cellH = (this.screenHalfY * 2) / this.gridRows;

		// Slight jitter within the chosen zone; pull slightly inward when re-entering from off-screen
		const inset = forceInsideScreen ? 0.72 : 0.92;
		this.targetAnchor.set(
			(center.x + (Math.random() - 0.5) * cellW * 0.45) * inset,
			this.centerY + (center.y - this.centerY + (Math.random() - 0.5) * cellH * 0.45) * inset,
		);
		this.stepsTowardTarget = 0;
	}

	private initializePath(): void {
		this.controlPoints = [];
		this.segments = [];
		this.headDistance = 0;
		this.tailDistance = 0;
		this.currentSnakeLength = 0;
		this.hasReachedInitialLength = false;
		this.stepCount = 0;
		this.prevTurn = -THREE.MathUtils.degToRad(26);
		this.cumulativeArcRad = -THREE.MathUtils.degToRad(26);
		this.arcDirection = -1;
		this.arcStepsLeft = 3;
		this.stepsInCurrentArc = 1;
		this.offScreenSteps = 0;

		// Enter cleanly from just outside the bottom-left screen edge, sweeping boldly up-right
		const entryX = -this.visibleWidth * 0.54;
		const entryY = this.centerY - this.visibleHeight * 0.24;
		const initialHeading = Math.atan2(this.visibleHeight * 0.58, this.visibleWidth * 0.38);

		const guardPoint = new THREE.Vector3(
			entryX - Math.cos(initialHeading + THREE.MathUtils.degToRad(26)) * this.baseStep,
			entryY - Math.sin(initialHeading + THREE.MathUtils.degToRad(26)) * this.baseStep,
			this.tubeZ,
		);
		const startPoint = new THREE.Vector3(entryX, entryY, this.tubeZ);

		// First interior waypoint sweeps cleanly inside the left side of the viewport
		const firstInside = new THREE.Vector3(
			entryX + Math.cos(initialHeading) * this.baseStep,
			entryY + Math.sin(initialHeading) * this.baseStep,
			this.tubeZ,
		);

		this.heading = initialHeading;
		this.pushControlPoint(guardPoint);
		this.pushControlPoint(startPoint);
		this.pushControlPoint(firstInside);

		// Aim the opening sweep toward the upper-center / upper-right zone
		const topMidIdx = (this.gridRows - 1) * this.gridCols + Math.min(1, this.gridCols - 1);
		const openingZone = this.zones[topMidIdx] ?? this.zones[0];
		if (openingZone) {
			const c = this.getZoneCenter(openingZone);
			this.targetAnchor.set(c.x, c.y);
		}

		this.ensurePathAhead();
	}

	private pushControlPoint(point: THREE.Vector3): void {
		this.controlPoints.push(point);
		const count = this.controlPoints.length;
		if (count >= 4) {
			const p0 = this.controlPoints[count - 4]!;
			const p1 = this.controlPoints[count - 3]!;
			const p2 = this.controlPoints[count - 2]!;
			const p3 = this.controlPoints[count - 1]!;
			const prevSeg = this.segments[this.segments.length - 1];
			const startDist = prevSeg ? prevSeg.startDist + prevSeg.length : 0;
			this.segments.push(createSplineSegment(p0, p1, p2, p3, startDist));
		}
	}

	private getTotalCommittedLength(): number {
		const last = this.segments[this.segments.length - 1];
		return last ? last.startDist + last.length : 0;
	}

	private ensurePathAhead(): void {
		// Always maintain at least 2 full steps of committed curve ahead of headDistance
		const minAhead = this.baseStep * 2.5;
		let guard = 0;
		while (this.getTotalCommittedLength() < this.headDistance + minAhead && guard < 16) {
			this.appendNextWideAngleWaypoint();
			guard++;
		}
	}

	private prunePathBehind(): void {
		// Keep at least 1 segment behind the tail so interpolation near tailDistance is always valid
		const pruneThreshold = this.tailDistance - this.baseStep * 0.75;
		let prunedDistance = 0;

		while (this.segments.length > 4) {
			const oldest = this.segments[0]!;
			if (oldest.startDist + oldest.length >= pruneThreshold) {
				break;
			}
			this.segments.shift();
			this.controlPoints.shift();
			prunedDistance += oldest.length;
		}

		// Rebase distances periodically so floating-point coordinates stay bounded forever
		if (prunedDistance > 0 && this.tailDistance > this.baseStep * 20) {
			const offset = this.segments[0]?.startDist ?? 0;
			if (offset > 0) {
				for (const seg of this.segments) {
					seg.startDist -= offset;
				}
				this.headDistance -= offset;
				this.tailDistance -= offset;
			}
		}
	}

	private isInsideScreen(x: number, y: number): boolean {
		return (
			x >= -this.screenHalfX &&
			x <= this.screenHalfX &&
			y >= this.centerY - this.screenHalfY &&
			y <= this.centerY + this.screenHalfY
		);
	}

	private isInsideOuterBounds(x: number, y: number): boolean {
		return (
			x >= -this.outerHalfX &&
			x <= this.outerHalfX &&
			y >= this.centerY - this.outerHalfY &&
			y <= this.centerY + this.outerHalfY
		);
	}

	/**
	 * Counts how many valid wide-angle 4-step continuations (>220° turning horizon) exist from (x1,
	 * y1, heading1) while staying strictly inside the outer roaming envelope.
	 */
	private evaluateLookaheadSurvivability(
		x1: number,
		y1: number,
		heading1: number,
		stepLen: number,
	): number {
		let validPaths = 0;
		const totalPaths =
			LOOKAHEAD_TURNS_D1.length *
			LOOKAHEAD_TURNS_D2.length *
			LOOKAHEAD_TURNS_D2.length *
			LOOKAHEAD_TURNS_D3.length;

		for (const turn2 of LOOKAHEAD_TURNS_D1) {
			const h2 = heading1 + turn2;
			const x2 = x1 + Math.cos(h2) * stepLen;
			const y2 = y1 + Math.sin(h2) * stepLen;
			if (!this.isInsideOuterBounds(x2, y2)) continue;

			for (const turn3 of LOOKAHEAD_TURNS_D2) {
				const h3 = h2 + turn3;
				const x3 = x2 + Math.cos(h3) * stepLen;
				const y3 = y2 + Math.sin(h3) * stepLen;
				if (!this.isInsideOuterBounds(x3, y3)) continue;

				for (const turn4 of LOOKAHEAD_TURNS_D2) {
					const h4 = h3 + turn4;
					const x4 = x3 + Math.cos(h4) * stepLen;
					const y4 = y3 + Math.sin(h4) * stepLen;
					if (!this.isInsideOuterBounds(x4, y4)) continue;

					for (const turn5 of LOOKAHEAD_TURNS_D3) {
						const h5 = h4 + turn5;
						const x5 = x4 + Math.cos(h5) * stepLen;
						const y5 = y4 + Math.sin(h5) * stepLen;
						if (this.isInsideOuterBounds(x5, y5)) {
							validPaths++;
						}
					}
				}
			}
		}

		return validPaths / totalPaths;
	}

	private appendNextWideAngleWaypoint(): void {
		const head = this.controlPoints[this.controlPoints.length - 1]!;
		this.stepCount++;
		this.stepsTowardTarget++;

		const headOnScreen = this.isInsideScreen(head.x, head.y);
		if (headOnScreen) {
			this.offScreenSteps = 0;
			this.markZoneVisited(head.x, head.y);
		} else {
			this.offScreenSteps++;
		}

		const distToTarget = Math.hypot(this.targetAnchor.x - head.x, this.targetAnchor.y - head.y);
		const targetOutsideScreen = !this.isInsideScreen(this.targetAnchor.x, this.targetAnchor.y);
		if (
			(!headOnScreen && targetOutsideScreen) ||
			distToTarget < this.baseStep * 0.95 ||
			this.stepsTowardTarget >= 5
		) {
			// Once the head has stepped off-screen, always guide the next arc smoothly back into view
			this.pickNextTargetZone(head.x, head.y, !headOnScreen);
		}

		// Collect currently visible snake body segments (excluding the immediate neck)
		const activeBodySegments: SplineSegment[] = [];
		const excludeTailCount = 2;
		const limit = Math.max(0, this.segments.length - excludeTailCount);
		for (let i = 0; i < limit; i++) {
			const seg = this.segments[i]!;
			if (seg.startDist + seg.length >= this.tailDistance) {
				activeBodySegments.push(seg);
			}
		}

		const headInsideOuter = this.isInsideOuterBounds(head.x, head.y);
		const stepScales = [0.95, 1.0];
		const bodyClearance = Math.max(this.tubeRadius * 6.5, this.baseStep * 0.52);
		const maxSingleArc = THREE.MathUtils.degToRad(155);
		const readyToInflect =
			this.arcStepsLeft <= 0 || Math.abs(this.cumulativeArcRad) >= maxSingleArc;

		let bestX = head.x + Math.cos(this.heading) * this.baseStep;
		let bestY = head.y + Math.sin(this.heading) * this.baseStep;
		let bestHeading = this.heading;
		let bestTurn = this.arcDirection * MIN_CURVE_RAD;
		let bestScore = -Infinity;

		for (const scale of stepScales) {
			const stepLen = this.baseStep * scale;

			for (let i = 0; i < CANDIDATE_TURN_COUNT; i++) {
				const ratio = (i / (CANDIDATE_TURN_COUNT - 1)) * 2 - 1;
				const turn = ratio * MAX_TURN_RAD;
				const candidateHeading = this.heading + turn;
				const cx = head.x + Math.cos(candidateHeading) * stepLen;
				const cy = head.y + Math.sin(candidateHeading) * stepLen;

				if (headInsideOuter && !this.isInsideOuterBounds(cx, cy)) {
					continue;
				}

				const survivability = this.evaluateLookaheadSurvivability(
					cx,
					cy,
					candidateHeading,
					this.baseStep,
				);

				let score = 0;

				if (headInsideOuter) {
					if (survivability <= 0) {
						score -= 1000;
					} else {
						score += survivability * 1.35;
					}
				} else {
					// Smooth recovery after an extreme window resize
					const oldCenterDist = Math.hypot(head.x, head.y - this.centerY);
					const newCenterDist = Math.hypot(cx, cy - this.centerY);
					score += ((oldCenterDist - newCenterDist) / Math.max(this.baseStep, 1e-4)) * 3.0;
					if (this.isInsideOuterBounds(cx, cy)) {
						score += 4.0 + survivability * 1.5;
					}
				}

				// 1. Target guidance + smooth re-entry pull whenever the snake arcs outside the screen
				const angleToTarget = Math.atan2(
					this.targetAnchor.y - head.y,
					this.targetAnchor.x - head.x,
				);
				const alignment = Math.cos(wrapAngle(candidateHeading - angleToTarget));
				const targetWeight = headOnScreen ? 1.45 : 2.1 + this.offScreenSteps * 1.1;
				score += alignment * targetWeight;

				const candidateOnScreen = this.isInsideScreen(cx, cy);
				if (headOnScreen && !candidateOnScreen && !targetOutsideScreen) {
					// Mild preference to stay mostly on-screen while still allowing graceful edge exits
					score -= 0.75;
				} else if (!headOnScreen && candidateOnScreen) {
					// Reward sweeping gracefully back into the visible screen after an off-screen loop
					score += 2.4 + this.offScreenSteps * 1.1;
				} else if (!headOnScreen && !candidateOnScreen) {
					// Keep off-screen excursions brief and graceful (1-2 steps outside the frame)
					score -= 1.6 + this.offScreenSteps * 1.5;
				}

				// 2. Anti-linearity guarantee: strongly avoid flat straight segments so the path
				// always flows with graceful, noticeable wide-angle curvature.
				const absTurn = Math.abs(turn);
				if (absTurn < MIN_CURVE_RAD) {
					const linearity = 1 - absTurn / MIN_CURVE_RAD;
					score -= linearity * linearity * 4.4;
				}

				// Keep curves generously wide (softly discourage hugging the max bend unless needed)
				if (absTurn > THREE.MathUtils.degToRad(46)) {
					score -= 0.4;
				}

				// 3. Rhythmic sweeping arches & smooth S-curve inflections (no nervous zig-zags, no spirals)
				const sameAsCurrentArc = Math.sign(turn) === this.arcDirection;
				const projectedArc =
					Math.sign(turn) === Math.sign(this.cumulativeArcRad)
						? Math.abs(this.cumulativeArcRad + turn)
						: 0;

				if (projectedArc > maxSingleArc) {
					// Unwind before looping into a tight circle/spiral
					score -= ((projectedArc - maxSingleArc) / MAX_TURN_RAD) * 2.8;
				}

				if (readyToInflect) {
					// Inflect smoothly into a wide-angled opposing arch (20°-34° entry avoids tight S-kinks)
					if (
						!sameAsCurrentArc &&
						absTurn >= MIN_CURVE_RAD &&
						absTurn <= THREE.MathUtils.degToRad(34)
					) {
						score += 1.35;
					} else if (!sameAsCurrentArc && absTurn > THREE.MathUtils.degToRad(36)) {
						score -= 0.8;
					}
				} else if (sameAsCurrentArc) {
					// Commit cleanly to the current wide sweeping arch for 3-4 steps
					if (absTurn >= MIN_CURVE_RAD && absTurn <= THREE.MathUtils.degToRad(44)) {
						score += this.stepsInCurrentArc < 3 ? 1.45 : 0.9;
					}
					const turnDelta = Math.abs(turn - this.prevTurn);
					score -= (turnDelta / MAX_TURN_RAD) * 0.7;
				} else if (this.stepsInCurrentArc < 3) {
					// Prevent tight S-wobbles mid-arch
					score -= 1.65;
				}

				// 4. Snake-like soft self-avoidance so it weaves around its own visible body
				let minBodyDist = Infinity;
				let crossesBody = false;
				for (const seg of activeBodySegments) {
					const dist = segmentToSegmentDistance2D(
						head.x,
						head.y,
						cx,
						cy,
						seg.p1.x,
						seg.p1.y,
						seg.p2.x,
						seg.p2.y,
					);
					if (dist === 0) {
						crossesBody = true;
						minBodyDist = 0;
						break;
					}
					if (dist < minBodyDist) {
						minBodyDist = dist;
					}
				}

				if (crossesBody) {
					score -= 3.8;
				} else if (minBodyDist < bodyClearance) {
					const proximity = 1 - minBodyDist / bodyClearance;
					score -= proximity * proximity * 2.6;
				}

				// Subtle jitter for organic variety
				score += (Math.random() - 0.5) * 0.14;

				if (score > bestScore) {
					bestScore = score;
					bestX = cx;
					bestY = cy;
					bestHeading = candidateHeading;
					bestTurn = turn;
				}
			}
		}

		// Graceful fallback if an abrupt resize left no strict in-bounds candidate
		if (bestScore === -Infinity) {
			const angleToCenter = Math.atan2(this.centerY - head.y, -head.x);
			const delta = THREE.MathUtils.clamp(
				wrapAngle(angleToCenter - this.heading),
				-RECOVERY_MAX_TURN_RAD,
				RECOVERY_MAX_TURN_RAD,
			);
			bestTurn = delta;
			bestHeading = this.heading + delta;
			bestX = head.x + Math.cos(bestHeading) * this.baseStep;
			bestY = head.y + Math.sin(bestHeading) * this.baseStep;
		}

		// Update arc rhythm & curvature memory
		this.prevTurn = bestTurn;
		const turnSign = Math.sign(bestTurn);
		if (turnSign !== 0 && turnSign === Math.sign(this.cumulativeArcRad)) {
			this.cumulativeArcRad += bestTurn;
		} else {
			this.cumulativeArcRad = bestTurn;
		}

		if (turnSign === this.arcDirection) {
			this.stepsInCurrentArc++;
			this.arcStepsLeft--;
			if (this.arcStepsLeft <= 0 || Math.abs(this.cumulativeArcRad) >= maxSingleArc) {
				this.arcDirection *= -1;
				this.arcStepsLeft = 3 + Math.floor(Math.random() * 2);
				this.stepsInCurrentArc = 0;
			}
		} else if (turnSign !== 0) {
			this.arcDirection = turnSign;
			this.arcStepsLeft = 2 + Math.floor(Math.random() * 2);
			this.stepsInCurrentArc = 1;
		}

		// Clean 3D over/under Z separation if the longer snake weaves across its own visible body
		let nextZ = THREE.MathUtils.lerp(head.z, this.tubeZ, 0.5);
		const clipThreshold = this.tubeRadius * 2.6;
		for (const seg of activeBodySegments) {
			const dist = segmentToSegmentDistance2D(
				head.x,
				head.y,
				bestX,
				bestY,
				seg.p1.x,
				seg.p1.y,
				seg.p2.x,
				seg.p2.y,
			);
			if (dist < clipThreshold) {
				const otherZ = (seg.p1.z + seg.p2.z) * 0.5;
				nextZ =
					otherZ >= this.tubeZ
						? this.tubeZ - this.tubeRadius * 2.15
						: this.tubeZ + this.tubeRadius * 2.15;
				break;
			}
		}

		this.heading = wrapAngle(bestHeading);
		this.pushControlPoint(new THREE.Vector3(bestX, bestY, nextZ));
	}

	private sampleAtDistance(
		distance: number,
		outPosition: THREE.Vector3,
		outTangent: THREE.Vector3,
	): void {
		const count = this.segments.length;
		if (count === 0) return;

		// Locate segment containing `distance`
		let seg = this.segments[count - 1]!;
		for (let i = 0; i < count; i++) {
			const candidate = this.segments[i]!;
			if (distance <= candidate.startDist + candidate.length || i === count - 1) {
				seg = candidate;
				break;
			}
		}

		const localDist = THREE.MathUtils.clamp(distance - seg.startDist, 0, seg.length);
		const cum = seg.cumLengths;

		// Binary search precomputed arc-length table for smooth constant-speed parameterization
		let lo = 0;
		let hi = ARC_SAMPLES;
		while (lo < hi - 1) {
			const mid = (lo + hi) >> 1;
			if (cum[mid]! <= localDist) {
				lo = mid;
			} else {
				hi = mid;
			}
		}

		const spanStart = cum[lo]!;
		const spanEnd = cum[lo + 1]!;
		const frac = spanEnd > spanStart ? (localDist - spanStart) / (spanEnd - spanStart) : 0;
		const u = (lo + frac) / ARC_SAMPLES;

		evaluateCentripetalSegment(seg, u, outPosition, outTangent);
	}

	private computeOrthonormalFrame(tangent: THREE.Vector3): void {
		// Curve lies close to the XY plane so Z_AXIS x T gives a 100% twist-free, flip-free frame
		this.frameNormal.crossVectors(Z_AXIS, tangent);
		if (this.frameNormal.lengthSq() < 1e-8) {
			this.frameNormal.set(0, 1, 0);
		} else {
			this.frameNormal.normalize();
		}
		this.frameBinormal.crossVectors(tangent, this.frameNormal).normalize();
	}

	private writeRing(
		ringIndex: number,
		center: THREE.Vector3,
		tangent: THREE.Vector3,
		radialScale: number,
		axialOffset: number,
		axialNormalComponent: number,
	): void {
		const vertsPerRing = this.radialSegments + 1;
		const baseVertex = ringIndex * vertsPerRing;
		const r = this.tubeRadius;

		const cx = center.x + tangent.x * axialOffset * r;
		const cy = center.y + tangent.y * axialOffset * r;
		const cz = center.z + tangent.z * axialOffset * r;

		const nxAxis = this.frameNormal.x;
		const nyAxis = this.frameNormal.y;
		const nzAxis = this.frameNormal.z;

		const bxAxis = this.frameBinormal.x;
		const byAxis = this.frameBinormal.y;
		const bzAxis = this.frameBinormal.z;

		const tx = tangent.x * axialNormalComponent;
		const ty = tangent.y * axialNormalComponent;
		const tz = tangent.z * axialNormalComponent;

		for (let j = 0; j < vertsPerRing; j++) {
			const cosT = this.cosAngles[j]!;
			const sinT = this.sinAngles[j]!;

			const rx = cosT * nxAxis + sinT * bxAxis;
			const ry = cosT * nyAxis + sinT * byAxis;
			const rz = cosT * nzAxis + sinT * bzAxis;

			const nrmX = tx + radialScale * rx;
			const nrmY = ty + radialScale * ry;
			const nrmZ = tz + radialScale * rz;

			const offset = (baseVertex + j) * 3;
			this.positions[offset] = cx + rx * (radialScale * r);
			this.positions[offset + 1] = cy + ry * (radialScale * r);
			this.positions[offset + 2] = cz + rz * (radialScale * r);

			this.normals[offset] = nrmX;
			this.normals[offset + 1] = nrmY;
			this.normals[offset + 2] = nrmZ;
		}
	}

	private rebuildMeshGeometry(): void {
		const visibleLength = this.headDistance - this.tailDistance;
		if (visibleLength < 1e-4 || this.segments.length === 0) {
			this.mesh.visible = false;
			return;
		}

		this.mesh.visible = true;

		// 1. Tail hemisphere cap (rings 0 .. capRings - 1)
		this.sampleAtDistance(this.tailDistance, this.sampleTmp.position, this.sampleTmp.tangent);
		this.computeOrthonormalFrame(this.sampleTmp.tangent);

		for (let k = 0; k < this.capRings; k++) {
			const phi = (k / this.capRings) * (Math.PI * 0.5);
			const sinPhi = Math.sin(phi);
			const cosPhi = Math.cos(phi);
			this.writeRing(k, this.sampleTmp.position, this.sampleTmp.tangent, sinPhi, -cosPhi, -cosPhi);
		}

		// 2. Main cylindrical tube body (rings capRings .. capRings + tubularSegments)
		for (let i = 0; i <= this.tubularSegments; i++) {
			const s = this.tailDistance + (i / this.tubularSegments) * visibleLength;
			this.sampleAtDistance(s, this.sampleTmp.position, this.sampleTmp.tangent);
			this.computeOrthonormalFrame(this.sampleTmp.tangent);
			this.writeRing(this.capRings + i, this.sampleTmp.position, this.sampleTmp.tangent, 1, 0, 0);
		}

		// 3. Head hemisphere cap (rings capRings + tubularSegments + 1 .. totalRings - 1)
		// sampleTmp already holds the exact head position, tangent, and frame!
		const headCapBase = this.capRings + this.tubularSegments;
		for (let k = 1; k <= this.capRings; k++) {
			const phi = (k / this.capRings) * (Math.PI * 0.5);
			const cosPhi = Math.cos(phi);
			const sinPhi = Math.sin(phi);
			this.writeRing(
				headCapBase + k,
				this.sampleTmp.position,
				this.sampleTmp.tangent,
				cosPhi,
				sinPhi,
				sinPhi,
			);
		}

		const posAttr = this.geometry.getAttribute("position") as THREE.BufferAttribute;
		const normAttr = this.geometry.getAttribute("normal") as THREE.BufferAttribute;
		posAttr.needsUpdate = true;
		normAttr.needsUpdate = true;
	}
}
