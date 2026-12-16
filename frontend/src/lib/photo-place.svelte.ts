import { toast } from 'svelte-sonner';
import {
	getEdge,
	getNode,
	updateEdge,
	updateNode,
	type EdgeTypeResponse,
	type NodeResponse,
	type NodeTypeResponse
} from '$lib/api/client';
import { errorMessage } from '$lib/api/errors';
import { locationText } from '$lib/field-types/location/format';
import { fetchAllEdgeTypes } from '$lib/edge-types';
import { effectiveSchema, fetchAllNodeTypes } from '$lib/node-types';
import { readPropMeta } from '$lib/prop-meta';
import { mergeAttributeSchemas } from '$lib/schema-meta';
import type { AttributesSchema } from '$lib/schema-types';

// A photo can say where it was taken. It is offered for the location of the item, or of the
// connection it is kept on, and never filled in unasked.

/** What a photo is kept on: an item, or a connection. */
export type PlaceTarget = 'node' | 'edge';

export type PhotoPoint = { lat: number; lon: number };

/** Counts the places set from a photo, so a page showing the item can read it again. */
export const photoPlaces = $state({ set: 0 });

/** The first location field of a schema whose value holds nothing. */
function firstEmptyLocation(
	schema: AttributesSchema | null | undefined,
	attributes: Record<string, unknown> | null | undefined
): { key: string; title: string } | null {
	for (const [key, prop] of Object.entries(schema?.properties ?? {})) {
		if (prop.type !== 'object' || readPropMeta(prop).kind !== 'location') continue;
		if (attributes?.[key] == null) return { key, title: prop.title ?? key };
	}
	return null;
}

/** The first of the item's location fields that holds nothing. */
export function emptyLocationField(
	item: Pick<NodeResponse, 'attributes' | 'extra_schema' | 'type'>,
	types: NodeTypeResponse[]
): { key: string; title: string } | null {
	const schema = mergeAttributeSchemas(
		effectiveSchema(types.find((type) => type.slug === item.type)),
		(item.extra_schema as AttributesSchema | null) ?? null
	);
	return firstEmptyLocation(schema, item.attributes);
}

/** The first of a connection's location fields that holds nothing. */
export function emptyEdgeLocationField(
	edge: { type: string; attributes?: Record<string, unknown> | null },
	types: Pick<EdgeTypeResponse, 'slug' | 'attributes_schema'>[]
): { key: string; title: string } | null {
	const schema = types.find((type) => type.slug === edge.type)?.attributes_schema;
	return firstEmptyLocation(
		(schema as AttributesSchema | null | undefined) ?? null,
		edge.attributes
	);
}

/** Write a photo's position to the field of the item or connection, reading it again first. */
export async function setPlace(
	id: string,
	field: { key: string; title: string },
	point: PhotoPoint,
	on: PlaceTarget = 'node'
) {
	// Read again, so nothing changed since the offer was made is written over.
	const place = { lat: point.lat, lon: point.lon, source: 'photo' };
	let failed: unknown;
	if (on === 'edge') {
		const current = await getEdge({ path: { edge_id: id } });
		if (!current.data) return void toast.error(errorMessage(current.error));
		const result = await updateEdge({
			path: { edge_id: id },
			body: { attributes: { ...current.data.attributes, [field.key]: place } }
		});
		failed = result.error;
	} else {
		const current = await getNode({ path: { node_id: id } });
		if (!current.data) return void toast.error(errorMessage(current.error));
		const result = await updateNode({
			path: { node_id: id },
			body: { attributes: { ...current.data.attributes, [field.key]: place } }
		});
		failed = result.error;
	}
	if (failed) return void toast.error(errorMessage(failed));
	photoPlaces.set += 1;
	toast.success(`${field.title} set from the photo`);
}

/** The first empty location field, or null where there is none or it cannot be read. */
export async function emptyPlaceField(id: string, on: PlaceTarget = 'node') {
	if (on === 'edge') {
		const [edge, types] = await Promise.all([
			getEdge({ path: { edge_id: id } }),
			fetchAllEdgeTypes()
		]);
		return edge.data && types ? emptyEdgeLocationField(edge.data, types) : null;
	}
	const [item, types] = await Promise.all([
		getNode({ path: { node_id: id } }),
		fetchAllNodeTypes()
	]);
	return item.data && types ? emptyLocationField(item.data, types) : null;
}

/** Offer the position a photo was taken at, where there is somewhere empty to keep it. */
export async function offerPhotoPlace(
	id: string,
	point: PhotoPoint | null | undefined,
	on: PlaceTarget = 'node'
) {
	if (!point) return;
	const field = await emptyPlaceField(id, on);
	if (!field) return;
	toast('This photo says where it was taken', {
		id: `photo-place-${id}`,
		description: locationText(point),
		duration: 15000,
		action: { label: `Set ${field.title}`, onClick: () => void setPlace(id, field, point, on) }
	});
}
