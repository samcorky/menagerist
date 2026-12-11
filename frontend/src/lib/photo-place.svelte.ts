import { toast } from 'svelte-sonner';
import { getNode, updateNode, type NodeResponse, type NodeTypeResponse } from '$lib/api/client';
import { errorMessage } from '$lib/api/errors';
import { locationText } from '$lib/field-types/location/format';
import { effectiveSchema, fetchAllNodeTypes } from '$lib/node-types';
import { readPropMeta } from '$lib/prop-meta';
import { mergeAttributeSchemas } from '$lib/schema-meta';
import type { AttributesSchema } from '$lib/schema-types';

// A photo can say where it was taken. It is offered for the item's location, never filled in
// unasked.

export type PhotoPoint = { lat: number; lon: number };

/** Counts the places set from a photo, so a page showing the item can read it again. */
export const photoPlaces = $state({ set: 0 });

/** The first of the item's location fields that holds nothing. */
export function emptyLocationField(
	item: Pick<NodeResponse, 'attributes' | 'extra_schema' | 'type'>,
	types: NodeTypeResponse[]
): { key: string; title: string } | null {
	const schema = mergeAttributeSchemas(
		effectiveSchema(types.find((type) => type.slug === item.type)),
		(item.extra_schema as AttributesSchema | null) ?? null
	);
	for (const [key, prop] of Object.entries(schema?.properties ?? {})) {
		if (prop.type !== 'object' || readPropMeta(prop).kind !== 'location') continue;
		if (item.attributes?.[key] == null) return { key, title: prop.title ?? key };
	}
	return null;
}

/** Write a photo's position to the item's field, reading the item again first. */
export async function setPlace(
	itemId: string,
	field: { key: string; title: string },
	point: PhotoPoint
) {
	// Read again, so nothing changed since the offer was made is written over.
	const current = await getNode({ path: { node_id: itemId } });
	if (!current.data) return void toast.error(errorMessage(current.error));
	const result = await updateNode({
		path: { node_id: itemId },
		body: {
			attributes: {
				...current.data.attributes,
				[field.key]: { lat: point.lat, lon: point.lon, source: 'photo' }
			}
		}
	});
	if (result.error) return void toast.error(errorMessage(result.error));
	photoPlaces.set += 1;
	toast.success(`${field.title} set from the photo`);
}

/** The item's first empty location field, or null where there is none or it cannot be read. */
export async function emptyPlaceField(itemId: string) {
	const [item, types] = await Promise.all([
		getNode({ path: { node_id: itemId } }),
		fetchAllNodeTypes()
	]);
	return item.data && types ? emptyLocationField(item.data, types) : null;
}

/** Offer the position a photo was taken at, where the item has somewhere empty to keep it. */
export async function offerPhotoPlace(itemId: string, point: PhotoPoint | null | undefined) {
	if (!point) return;
	const field = await emptyPlaceField(itemId);
	if (!field) return;
	toast('This photo says where it was taken', {
		id: `photo-place-${itemId}`,
		description: locationText(point),
		duration: 15000,
		action: { label: `Set ${field.title}`, onClick: () => void setPlace(itemId, field, point) }
	});
}
