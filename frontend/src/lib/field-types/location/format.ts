/** How the "Show as" choice reads a location; `both` is the default. */
export type LocationDisplay = 'both' | 'coordinates' | 'label';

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
