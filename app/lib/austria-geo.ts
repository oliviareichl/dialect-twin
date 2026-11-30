export interface GeoCoordinates {
	lat: number;
	lng: number;
}

/**
 * Geographic extremes of Austria matching the north-up Web Mercator outline of
 * `public/assets/models/austria_map.glb` (aspect ~1.93:1).
 */
export const AUSTRIA_GEO_BOUNDS = {
	minLng: 9.5307, // Bangs, Vorarlberg
	maxLng: 17.1607, // Deutsch Jahrndorf, Burgenland
	minLat: 46.3723, // Eisenkappel-Vellach, Kärnten
	maxLat: 49.0205, // Rottal / Haugschlag, Niederösterreich
} as const;

function mercatorY(latDeg: number): number {
	const rad = (latDeg * Math.PI) / 180;
	return Math.log(Math.tan(Math.PI / 4 + rad / 2));
}

const MERCATOR_MIN_Y = mercatorY(AUSTRIA_GEO_BOUNDS.minLat);
const MERCATOR_MAX_Y = mercatorY(AUSTRIA_GEO_BOUNDS.maxLat);

/**
 * Projects an Austrian (lat, lng) pair into normalized UV coordinates `[0..1, 0..1]` across the
 * bounding box of `austria_map.glb` (u: West -> East, v: South -> North).
 */
export function projectAustriaLatLng(lat: number, lng: number): { u: number; v: number } {
	const clampedLng = Math.min(AUSTRIA_GEO_BOUNDS.maxLng, Math.max(AUSTRIA_GEO_BOUNDS.minLng, lng));
	const clampedLat = Math.min(AUSTRIA_GEO_BOUNDS.maxLat, Math.max(AUSTRIA_GEO_BOUNDS.minLat, lat));

	const u =
		(clampedLng - AUSTRIA_GEO_BOUNDS.minLng) /
		(AUSTRIA_GEO_BOUNDS.maxLng - AUSTRIA_GEO_BOUNDS.minLng);
	const v = (mercatorY(clampedLat) - MERCATOR_MIN_Y) / (MERCATOR_MAX_Y - MERCATOR_MIN_Y);

	return { u, v };
}

/**
 * Interior bounding boxes strictly inside Austria's border so random mock coordinates always land
 * directly on the 3D Austria landmass rather than in neighboring countries.
 */
const AUSTRIA_INTERIOR_ZONES: ReadonlyArray<{
	minLat: number;
	maxLat: number;
	minLng: number;
	maxLng: number;
	weight: number;
}> = [
	// Vorarlberg
	{ minLat: 47.12, maxLat: 47.42, minLng: 9.68, maxLng: 10.02, weight: 4 },
	// Nordtirol
	{ minLat: 47.1, maxLat: 47.38, minLng: 10.48, maxLng: 12.22, weight: 12 },
	// Salzburg & Innergebirg (avoiding Berchtesgaden border notch)
	{ minLat: 47.14, maxLat: 47.74, minLng: 13.15, maxLng: 13.78, weight: 12 },
	// Oberösterreich
	{ minLat: 47.78, maxLat: 48.42, minLng: 13.35, maxLng: 14.68, weight: 16 },
	// Niederösterreich & Wien
	{ minLat: 47.85, maxLat: 48.64, minLng: 14.85, maxLng: 16.55, weight: 22 },
	// Steiermark
	{ minLat: 46.88, maxLat: 47.58, minLng: 13.95, maxLng: 15.92, weight: 19 },
	// Kärnten
	{ minLat: 46.62, maxLat: 46.98, minLng: 13.18, maxLng: 14.72, weight: 11 },
	// Burgenland (Süd-/Mittelburgenland interior)
	{ minLat: 47.22, maxLat: 47.55, minLng: 16.22, maxLng: 16.42, weight: 4 },
];

const TOTAL_ZONE_WEIGHT = AUSTRIA_INTERIOR_ZONES.reduce((sum, z) => sum + z.weight, 0);

/**
 * Generates a random mock (lat, lng) coordinate guaranteed to lie inside Austria. Replace this call
 * once the quiz API returns real coordinates for the twin.
 */
export function getRandomAustriaCoordinates(): GeoCoordinates {
	let pick = Math.random() * TOTAL_ZONE_WEIGHT;
	let chosen = AUSTRIA_INTERIOR_ZONES[0]!;

	for (const zone of AUSTRIA_INTERIOR_ZONES) {
		pick -= zone.weight;
		if (pick <= 0) {
			chosen = zone;
			break;
		}
	}

	const lat = chosen.minLat + Math.random() * (chosen.maxLat - chosen.minLat);
	const lng = chosen.minLng + Math.random() * (chosen.maxLng - chosen.minLng);

	return {
		lat: Number(lat.toFixed(4)),
		lng: Number(lng.toFixed(4)),
	};
}

export function formatCoordinates(lat: number, lng: number): string {
	const latDir = lat >= 0 ? "N" : "S";
	const lngDir = lng >= 0 ? "E" : "W";
	return `${Math.abs(lat).toFixed(3)}° ${latDir} · ${Math.abs(lng).toFixed(3)}° ${lngDir}`;
}
