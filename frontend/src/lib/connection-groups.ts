import { reverseName } from '$lib/capture-connection';

type GroupedEdge = { id: string; type: string; source_id: string; target_id: string };
type RelationshipType = {
	slug: string;
	label: string;
	reverse_label?: string | null;
	directional?: boolean;
};

/** An item's connections of one relationship read one way, as its page shows them. */
export type ConnectionGroup<E extends GroupedEdge> = {
	key: string;
	slug: string;
	/** The relationship as read from this item: "Signed by", or "Signed" the other way. */
	label: string;
	/** Whether this item is where the connections start, so more can be added from here. */
	outgoing: boolean;
	/** False where both ends read the same, so connections either way share the group. */
	directed: boolean;
	edges: E[];
};

/**
 * Group `edges` by relationship and direction, in the order the relationship types are listed,
 * each one's connections in the order given. A relationship that is not loaded comes last,
 * named by its slug.
 */
export function groupConnections<E extends GroupedEdge>(
	edges: readonly E[],
	itemId: string,
	types: readonly RelationshipType[]
): ConnectionGroup<E>[] {
	const order = new Map(types.map((type, index) => [type.slug, index]));
	const bySlug = new Map(types.map((type) => [type.slug, type]));
	const groups = new Map<string, ConnectionGroup<E>>();
	for (const edge of edges) {
		const type = bySlug.get(edge.type);
		const reversed = type ? reverseName(type) : null;
		const directed = !type || reversed !== null;
		const outgoing = !directed || edge.source_id === itemId;
		const key = `${edge.type}:${outgoing ? 'out' : 'in'}`;
		let group = groups.get(key);
		if (!group) {
			const label = type ? (outgoing ? type.label : (reversed ?? type.label)) : edge.type;
			group = { key, slug: edge.type, label, outgoing, directed, edges: [] };
			groups.set(key, group);
		}
		group.edges.push(edge);
	}
	const rank = (group: ConnectionGroup<E>) =>
		(order.get(group.slug) ?? types.length) * 2 + (group.outgoing ? 0 : 1);
	return [...groups.values()].sort((a, b) => rank(a) - rank(b));
}
