// Photos that say where they were taken, grouped to show on a map of what is in view.
import type { MapGroupResponse } from '$lib/api/client';
import type { Area } from '$lib/field-types/location/map-places';

export type PhotoPlace = {
	id: string;
	name: string;
	thumbnail: string | null;
	lat: number;
	lon: number;
};

/** How many photos a group lists, for the card that opens over it. */
export const PHOTOS_LISTED = 10;

/** East of `west`, counted from 0 to 360 so that a view across the 180th meridian works. */
const eastOf = (lon: number, west: number) => (((lon - west) % 360) + 360) % 360;

/**
 * The photos in `area`, grouped into the squares of a grid `columns` wide. Photos in one square
 * share a marker, which is how the map keeps a crowd of them readable.
 */
export function groupPhotos(
	photos: readonly PhotoPlace[],
	area: Area,
	columns: number
): MapGroupResponse[] {
	const width = area.east >= area.west ? area.east - area.west : area.east + 360 - area.west;
	const height = area.north - area.south;
	const cells = new Map<string, PhotoPlace[]>();
	for (const photo of photos) {
		const across = eastOf(photo.lon, area.west);
		if (photo.lat < area.south || photo.lat > area.north || across > width) continue;
		const column = width === 0 ? 0 : Math.min(columns - 1, Math.floor((across / width) * columns));
		const row =
			height === 0
				? 0
				: Math.min(columns - 1, Math.floor(((photo.lat - area.south) / height) * columns));
		const key = `${column}:${row}`;
		cells.set(key, [...(cells.get(key) ?? []), photo]);
	}
	return [...cells.values()].map((members) => {
		const lats = members.map((m) => m.lat);
		const lons = members.map((m) => m.lon);
		const mean = (values: number[]) => values.reduce((sum, v) => sum + v, 0) / values.length;
		return {
			count: members.length,
			lat: mean(lats),
			lon: mean(lons),
			area: {
				south: Math.min(...lats),
				north: Math.max(...lats),
				west: Math.min(...lons),
				east: Math.max(...lons)
			},
			items: members.slice(0, PHOTOS_LISTED).map((m) => ({
				id: m.id,
				name: m.name,
				type: null,
				cover_thumbnail_url: m.thumbnail
			}))
		};
	});
}
