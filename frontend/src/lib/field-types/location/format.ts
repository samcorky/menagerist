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

/** A coordinate to at most six decimal places, with no trailing zeros and never "-0". */
export function roundCoordinate(value: number): number {
	return Number(value.toFixed(PLACES)) + 0;
}

function parts(raw: unknown): { coordinates: string; label: string } {
	const { lat, lon, label } = (typeof raw === 'object' && raw !== null ? raw : {}) as Record<
		string,
		unknown
	>;
	const north = number(lat);
	const east = number(lon);
	return {
		coordinates:
			north === null || east === null ? '' : `${roundCoordinate(north)}, ${roundCoordinate(east)}`,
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
	return locationText(raw, display === 'coordinates' ? 'coordinates' : 'label');
}
