/** The values of the location conditions: near a point, within a box, or in a saved area. */

export type NearValue = { lat: number; lon: number; radius_m: number };
export type BoxValue = { south: number; west: number; north: number; east: number };
export type AreaValue = { area: string };
export type DistanceUnits = 'kilometres' | 'miles';

/** Half way round the Earth, in metres: nothing is farther (backend graph/domain/location.py). */
export const MAX_RADIUS_M = Math.PI * 6_371_008.8;

const METRES: Record<DistanceUnits, number> = { kilometres: 1000, miles: 1609.344 };
export const UNIT_LABELS: Record<DistanceUnits, string> = { kilometres: 'km', miles: 'miles' };
/** The distance a new "near" condition starts with. */
export const DEFAULT_DISTANCE: Record<DistanceUnits, number> = { kilometres: 5, miles: 3 };

export function distanceUnits(preference: unknown): DistanceUnits {
	return preference === 'miles' ? 'miles' : 'kilometres';
}

export function toMetres(distance: number, units: DistanceUnits): number {
	return Math.round(distance * METRES[units]);
}

/** The distance as a person reads it, to at most two decimal places. */
export function fromMetres(metres: number, units: DistanceUnits): number {
	return Math.round((metres / METRES[units]) * 100) / 100;
}

const within = (value: unknown, limit: number) =>
	typeof value === 'number' && Math.abs(value) <= limit;

/** A latitude and longitude that are both there and on the globe, whatever else is too. */
export function isPoint(value: unknown): value is { lat: number; lon: number } {
	if (typeof value !== 'object' || value === null) return false;
	const { lat, lon } = value as Record<string, unknown>;
	return within(lat, 90) && within(lon, 180);
}

function hasKeys(value: unknown, keys: string): value is Record<string, unknown> {
	return typeof value === 'object' && value !== null && Object.keys(value).sort().join() === keys;
}

export function isNearValue(value: unknown): value is NearValue {
	if (!hasKeys(value, 'lat,lon,radius_m')) return false;
	const radius = value.radius_m;
	return (
		within(value.lat, 90) &&
		within(value.lon, 180) &&
		typeof radius === 'number' &&
		radius > 0 &&
		radius <= MAX_RADIUS_M
	);
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isAreaValue(value: unknown): value is AreaValue {
	return hasKeys(value, 'area') && typeof value.area === 'string' && UUID.test(value.area);
}

export function isBoxValue(value: unknown): value is BoxValue {
	return (
		hasKeys(value, 'east,north,south,west') &&
		within(value.south, 90) &&
		within(value.north, 90) &&
		within(value.west, 180) &&
		within(value.east, 180) &&
		(value.south as number) <= (value.north as number)
	);
}
