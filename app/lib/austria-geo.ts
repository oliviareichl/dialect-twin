export interface GeoCoordinates {
	lat: number;
	lng: number;
}

export interface ResolvedLocation {
	lat: number;
	lng: number;
	isApproximate: boolean;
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
 * Checks whether a `(lat, lng)` pair is a valid finite Austrian coordinate (filtering out `0, 0`
 * sentinel entries and nulls).
 */
export function isValidAustriaCoordinates(
	lat: number | null | undefined,
	lng: number | null | undefined,
): boolean {
	return (
		typeof lat === "number" &&
		typeof lng === "number" &&
		Number.isFinite(lat) &&
		Number.isFinite(lng) &&
		lat >= 46.0 &&
		lat <= 49.5 &&
		lng >= 9.0 &&
		lng <= 17.6
	);
}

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
 * Deterministic regional centroids used ONLY for the ~1.3% of survey records whose PLZ lacks a
 * geocoded `(lat, lon)` in the dataset bundle.
 */
const BUNDESLAND_CENTROIDS: Readonly<Record<string, GeoCoordinates>> = {
	Burgenland: { lat: 47.503, lng: 16.418 },
	Kärnten: { lat: 46.722, lng: 14.18 },
	Niederösterreich: { lat: 48.204, lng: 15.625 },
	Oberösterreich: { lat: 48.159, lng: 14.028 },
	Salzburg: { lat: 47.48, lng: 13.19 },
	Steiermark: { lat: 47.18, lng: 15.14 },
	Tirol: { lat: 47.269, lng: 11.404 },
	Vorarlberg: { lat: 47.346, lng: 9.742 },
	Wien: { lat: 48.2082, lng: 16.3738 },
};

/**
 * Resolves a twin's real `(lat, lon)` from the API response, falling back deterministically to the
 * twin's Bundesland centroid only if the record has no valid coordinates.
 */
export function resolveTwinCoordinates(input: {
	lat?: number | null;
	lon?: number | null;
	bundesland?: string | null;
}): ResolvedLocation | null {
	if (isValidAustriaCoordinates(input.lat, input.lon)) {
		return {
			lat: input.lat!,
			lng: input.lon!,
			isApproximate: false,
		};
	}

	const regionFallback = input.bundesland ? BUNDESLAND_CENTROIDS[input.bundesland] : undefined;
	if (regionFallback) {
		return {
			lat: regionFallback.lat,
			lng: regionFallback.lng,
			isApproximate: true,
		};
	}

	return null;
}

export function formatCoordinates(lat: number, lng: number): string {
	const latDir = lat >= 0 ? "N" : "S";
	const lngDir = lng >= 0 ? "E" : "W";
	return `${Math.abs(lat).toFixed(3)}° ${latDir} · ${Math.abs(lng).toFixed(3)}° ${lngDir}`;
}
