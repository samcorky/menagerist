/** A place's outline: polygons of rings of [longitude, latitude] corners. */
export type Outline = [number, number][][][];

const isCorner = (corner: unknown) =>
	Array.isArray(corner) && corner.length === 2 && corner.every((n) => Number.isFinite(n));

const isListOf = (value: unknown, each: (entry: unknown) => boolean): boolean =>
	Array.isArray(value) && value.length > 0 && value.every(each);

/**
 * The outline kept with a place, or null. It arrives as it is stored, or as the text the edit
 * form holds; anything that is not an outline is nothing to draw.
 */
export function areaOf(raw: unknown): Outline | null {
	let area = (raw as { area?: unknown } | null | undefined)?.area;
	if (typeof area === 'string') {
		try {
			area = JSON.parse(area);
		} catch {
			return null;
		}
	}
	const polygon = (rings: unknown) => isListOf(rings, (ring) => isListOf(ring, isCorner));
	return isListOf(area, polygon) ? (area as Outline) : null;
}

/** How the "Show as" choice reads a location; `both` is the default. */
export type LocationDisplay = 'both' | 'coordinates' | 'label';

/** How closely a field shows a place; saved places stay exact, only the showing is reduced. */
export type LocationPrecision = 'exact' | '100m' | '1km' | '10km';

// Decimal places of a degree: 0.001 is about 110 m, 0.01 about 1.1 km, 0.1 about 11 km.
const PRECISION_PLACES: Record<Exclude<LocationPrecision, 'exact'>, number> = {
	'100m': 3,
	'1km': 2,
	'10km': 1
};

/** The precision a field's stored choice names; anything unknown means exact. */
export function precisionOf(stored: unknown): LocationPrecision {
	return stored === '100m' || stored === '1km' || stored === '10km' ? stored : 'exact';
}

const COARSENESS: LocationPrecision[] = ['exact', '100m', '1km', '10km'];

/** The least precise of these, which is how much a map of several fields may show. */
export function coarsest(precisions: readonly LocationPrecision[]): LocationPrecision {
	return precisions.reduce(
		(worst, next) => (COARSENESS.indexOf(next) > COARSENESS.indexOf(worst) ? next : worst),
		'exact' as LocationPrecision
	);
}

/** Decimal places a point keeps at this precision, or null for all of them. */
export function placesFor(precision: LocationPrecision): number | null {
	return precision === 'exact' ? null : PRECISION_PLACES[precision];
}

/**
 * A stored place as a field of this precision shows it. A reduced place has its name dropped as
 * well, since a name such as a street address would give the exact place away.
 */
export function blurPlace(raw: unknown, precision: LocationPrecision): unknown {
	if (precision === 'exact') return raw;
	const point = pointOf(raw);
	if (!point) return raw;
	const places = PRECISION_PLACES[precision];
	return { lat: roundCoordinate(point.lat, places), lon: roundCoordinate(point.lon, places) };
}

/** About 0.1 m, the most a coordinate keeps (see DECISIONS, "Locations"). */
const PLACES = 6;

// Read-mode callers pass values through `attributesToRows`, which makes every part a string.
function number(raw: unknown): number | null {
	if (typeof raw !== 'number' && (typeof raw !== 'string' || raw.trim() === '')) return null;
	const value = Number(raw);
	return Number.isFinite(value) ? value : null;
}

/** About 11 m: enough to tell places apart on a card without filling it. */
const SHORT_PLACES = 4;

/** A coordinate to at most six decimal places, with no trailing zeros and never "-0". */
export function roundCoordinate(value: number, places: number = PLACES): number {
	return Number(value.toFixed(places)) + 0;
}

/** The point a stored value holds, or null while either half is missing or unreadable. */
export function pointOf(raw: unknown): { lat: number; lon: number } | null {
	const { lat, lon } = (typeof raw === 'object' && raw !== null ? raw : {}) as Record<
		string,
		unknown
	>;
	const north = number(lat);
	const east = number(lon);
	return north === null || east === null ? null : { lat: north, lon: east };
}

function parts(raw: unknown, places = PLACES): { coordinates: string; label: string } {
	const point = pointOf(raw);
	const label = (raw as { label?: unknown } | null | undefined)?.label;
	return {
		coordinates: point
			? `${roundCoordinate(point.lat, places)}, ${roundCoordinate(point.lon, places)}`
			: '',
		label: typeof label === 'string' ? label.trim() : ''
	};
}

/**
 * A location as one line of text, or "" when it holds nothing. Asking for the label of a place
 * that has none gives its coordinates, so a set value never reads as empty.
 */
export function locationText(raw: unknown, display: LocationDisplay = 'both'): string {
	const { coordinates, label } = parts(raw);
	if (display === 'coordinates') return coordinates || label;
	if (display === 'label' || !coordinates) return label || coordinates;
	return label ? `${label} (${coordinates})` : coordinates;
}

/** The short form for a card: the place's name where there is one and it is wanted. */
export function locationSummary(raw: unknown, display: LocationDisplay = 'both'): string {
	const { coordinates, label } = parts(raw, SHORT_PLACES);
	return display === 'coordinates' ? coordinates || label : label || coordinates;
}
