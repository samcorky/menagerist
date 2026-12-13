// Which of an item's location fields put it at a spot on the map.
import type { Catalogue } from '$lib/query/fields';
import { readPropMeta } from '$lib/schema-meta';
import { blurPlace, locationText, pointOf, precisionOf, type LocationPrecision } from './format';
import type { Area, Field } from './map-places';

/** One place of one item, as a card says it. */
export type PlaceOfItem = { field: string; place: string };

type Item = {
	type?: string | null;
	attributes?: Record<string, unknown> | null;
	extra_schema?: Record<string, unknown> | null;
};

// A point is stored to six decimal places, so an edge is never missed by rounding.
const SLACK = 1e-6;

function holds(area: Area, point: { lat: number; lon: number }): boolean {
	if (point.lat < area.south - SLACK || point.lat > area.north + SLACK) return false;
	const east = point.lon <= area.east + SLACK;
	const west = point.lon >= area.west - SLACK;
	return area.west <= area.east ? east && west : east || west;
}

type Found = { key: string; subKey: string; label: string; precision: LocationPrecision };

/** The location fields this item has: its type's, and any of its own. */
function locationFields(item: Item, catalogue: Catalogue): Found[] {
	const typed = catalogue.fields
		.filter((f) => f.type === item.type && f.kind === 'location' && !f.archived)
		.map((f) => ({
			key: f.key,
			subKey: f.subKey ?? '',
			label: f.label,
			precision: precisionOf(readPropMeta(f.prop).precision)
		}));
	const own = Object.entries(
		(item.extra_schema?.properties ?? {}) as Record<string, Record<string, unknown>>
	).flatMap(([key, prop]) => {
		const meta = readPropMeta(prop);
		if (meta.kind !== 'location' || meta.archived) return [];
		const label = typeof prop.title === 'string' && prop.title ? prop.title : key;
		return [{ key, subKey: '', label, precision: precisionOf(meta.precision) }];
	});
	return [...typed, ...own];
}

/**
 * The item's places inside `area`, each with the field it is in, shown no more precisely than the
 * field allows. With a `field` chosen for the map, only that field's.
 */
export function placesAt(
	item: Item,
	catalogue: Catalogue,
	area: Area,
	field: Field | null
): PlaceOfItem[] {
	return locationFields(item, catalogue)
		.filter((f) => !field || (f.key === field.key && f.subKey === field.sub_key))
		.flatMap((f) => {
			const value = item.attributes?.[f.key];
			const values = f.subKey
				? (Array.isArray(value) ? value : []).map(
						(row) => (row as Record<string, unknown> | null)?.[f.subKey]
					)
				: [value];
			return values.flatMap((raw) => {
				const point = pointOf(raw);
				if (!point || !holds(area, point)) return [];
				return [{ field: f.label, place: locationText(blurPlace(raw, f.precision)) }];
			});
		});
}
