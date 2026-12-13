// Reading an area from a GeoJSON file: every polygon in it, as one outline.
type Ring = [number, number][];

// As the server has it: corners over all rings, each ring's closing one included.
export const MAX_POINTS = 20_000;
const MIN_RING = 4;

export type ImportedArea = {
	/** Rings of [longitude, latitude] corners, each ending where it began. */
	outline: Ring[];
	/** The name the file gives it, if it gives one. */
	name: string | null;
};

const record = (value: unknown): Record<string, unknown> =>
	value && typeof value === 'object' ? (value as Record<string, unknown>) : {};
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

/** The rings of every polygon under `node`, wherever GeoJSON may nest them. */
function ringsOf(node: unknown): unknown[] {
	const { type, features, geometry, geometries, coordinates } = record(node);
	if (type === 'FeatureCollection') return list(features).flatMap(ringsOf);
	if (type === 'Feature') return ringsOf(geometry);
	if (type === 'GeometryCollection') return list(geometries).flatMap(ringsOf);
	if (type === 'Polygon') return list(coordinates);
	if (type === 'MultiPolygon') return list(coordinates).flatMap(list);
	return [];
}

/** A ring ending where it began, or null if a corner is not a place on the globe. */
function closed(ring: unknown): Ring | null {
	const corners: Ring = [];
	for (const corner of list(ring)) {
		const [lon, lat] = list(corner);
		if (typeof lon !== 'number' || typeof lat !== 'number') return null;
		if (!(Math.abs(lon) <= 180 && Math.abs(lat) <= 90)) return null;
		corners.push([lon, lat]);
	}
	const [first, last] = [corners[0], corners.at(-1)];
	if (first && (first[0] !== last![0] || first[1] !== last![1])) corners.push(first);
	return corners.length < MIN_RING ? null : corners;
}

function nameOf(node: unknown): string | null {
	const { properties, features, name } = record(node);
	const only = list(features).length === 1 ? nameOf(list(features)[0]) : null;
	const found = record(properties).name ?? name ?? only;
	return typeof found === 'string' && found.trim() ? found.trim() : null;
}

/** The area in a GeoJSON file's text, or why it has none to use. */
export function readArea(text: string): ImportedArea | string {
	let node: unknown;
	try {
		node = JSON.parse(text);
	} catch {
		return 'That file is not GeoJSON.';
	}
	const found = ringsOf(node);
	if (found.length === 0) return 'That file has no polygon in it.';
	const outline = found.map(closed);
	if (outline.some((ring) => ring === null)) {
		return 'That file has a shape with too few corners, or a corner that is not on the globe.';
	}
	const rings = outline as Ring[];
	const points = rings.reduce((sum, ring) => sum + ring.length, 0);
	if (points > MAX_POINTS) {
		return `That outline has more than ${MAX_POINTS.toLocaleString('en-GB')} corners. Simplify it and try again.`;
	}
	return { outline: rings, name: nameOf(node) };
}
