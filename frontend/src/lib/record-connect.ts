import type { EdgeTypeResponse } from '$lib/api/client';
import { fitsLimits, type ParentsByType } from '$lib/connection-limits';

// Connecting two of the person's items from a source record's page: the record's own item and a
// related record's item (#368). Nothing here knows what the records are; the connection types and
// their limits say which ways two items can be joined.

/** The one item a record is, or null with none or several: with two copies it is not clear which. */
export function soleItem(ids: readonly string[]): string | null {
	return ids.length === 1 ? ids[0] : null;
}

/** The items an item is already connected to, whichever end it is. */
export function connectedTo(
	edges: readonly { source_id: string; target_id: string }[],
	own: string
): Set<string> {
	const found = new Set<string>();
	for (const edge of edges) {
		if (edge.source_id === own) found.add(edge.target_id);
		else if (edge.target_id === own) found.add(edge.source_id);
	}
	return found;
}

/** One way two items can be joined, worded from the page's own item. */
export type Way = { slug: string; label: string; sourceId: string; targetId: string };

/**
 * The ways `own` and `other` can be connected: each connection type whose limits allow the page's
 * item at the start, else, failing that, at the end. A type that reads differently from its other
 * end is worded from the page's item, so "Stars" is not shown as "Starred in".
 */
export function waysToConnect(
	types: readonly EdgeTypeResponse[],
	own: { id: string; type: string | null },
	other: { id: string; type: string | null },
	parents?: ParentsByType
): Way[] {
	const ways: Way[] = [];
	for (const type of types) {
		if (fitsLimits(type, own.type, other.type, parents)) {
			ways.push({ slug: type.slug, label: type.label, sourceId: own.id, targetId: other.id });
		} else if (fitsLimits(type, other.type, own.type, parents)) {
			ways.push({
				slug: type.slug,
				label: type.reverse_label ?? type.label,
				sourceId: other.id,
				targetId: own.id
			});
		}
	}
	return ways;
}
