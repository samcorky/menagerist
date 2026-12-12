// The places of matching items, and the arithmetic of showing them on a map that wraps.
import {
	mapNodes,
	type MapAreaSchema,
	type MapGroupResponse,
	type NodeMapResponse
} from '$lib/api/client';
import { errorMessage } from '$lib/api/errors';
import type { Query } from '$lib/query/types';
import { placesFor, roundCoordinate, type LocationPrecision } from './format';

export type Area = MapAreaSchema;
export type Field = { key: string; sub_key: string };

export const WORLD: Area = { south: -90, west: -180, north: 90, east: 180 };

// How wide a square of the grid should look, in pixels.
const SQUARE_PX = 64;
const MAX_COLUMNS = 32;

/** How many squares to cut the longer side of a map of this size into. */
export function columnsFor(width: number, height: number): number {
	return Math.min(MAX_COLUMNS, Math.max(1, Math.round(Math.max(width, height) / SQUARE_PX)));
}

const clamp = (value: number, limit: number) => Math.min(limit, Math.max(-limit, value));

/** `lon` brought into -180 to 180, leaving 180 itself alone. */
export function wrap(lon: number): number {
	return lon >= -180 && lon <= 180 ? lon : ((((lon + 180) % 360) + 360) % 360) - 180;
}

/** The part of the world in view, from edges that may run past 180 degrees. */
export function viewArea(south: number, west: number, north: number, east: number): Area {
	const all = east - west >= 360;
	return {
		south: clamp(south, 90),
		west: all ? -180 : wrap(west),
		north: clamp(north, 90),
		east: all ? 180 : wrap(east)
	};
}

/** The copy of `lon` nearest to `centre`, so a marker is drawn where the map is looking. */
export function lonNear(lon: number, centre: number): number {
	return lon + 360 * Math.round((centre - lon) / 360);
}

/** The eastern edge counted past 180 where the box crosses it, for the map to fit. */
export function eastEdge(area: Area): number {
	return area.east < area.west ? area.east + 360 : area.east;
}

/** The smallest box round every group's, or null when there are none. */
export function around(areas: readonly Area[]): Area | null {
	if (areas.length === 0) return null;
	return {
		south: Math.min(...areas.map((a) => a.south)),
		west: Math.min(...areas.map((a) => a.west)),
		north: Math.max(...areas.map((a) => a.north)),
		east: Math.max(...areas.map(eastEdge))
	};
}

/** The grouped places in `area`, or why they cannot be had. */
export async function fetchPlaces(
	query: Query,
	area: Area,
	columns: number,
	field: Field | null
): Promise<NodeMapResponse | string> {
	const failed = 'The map could not be loaded. Try again shortly.';
	try {
		const result = await mapNodes({ body: { query, area, columns, field } });
		return result.data ?? errorMessage(result.error) ?? failed;
	} catch {
		return failed;
	}
}

/**
 * The groups as a map of fields of this precision may show them: each at its rounded place, with
 * its box widened to whole steps so that it still holds the group without giving its edges away.
 */
export function blurGroups(
	groups: readonly MapGroupResponse[],
	precision: LocationPrecision
): MapGroupResponse[] {
	const places = placesFor(precision);
	if (places === null) return [...groups];
	const scale = 10 ** places;
	const down = (value: number) => roundCoordinate(Math.floor(value * scale) / scale, places);
	const up = (value: number) => roundCoordinate(Math.ceil(value * scale) / scale, places);
	return groups.map((group) => ({
		...group,
		lat: roundCoordinate(group.lat, places),
		lon: roundCoordinate(group.lon, places),
		area: {
			south: down(group.area.south),
			west: down(group.area.west),
			north: up(group.area.north),
			east: up(group.area.east)
		}
	}));
}
