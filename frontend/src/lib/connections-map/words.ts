import type { ConnectionsMapItemResponse, ConnectionsMapResponse } from '$lib/api/client';
import { groupConnections } from '$lib/connection-groups';
import type { Line } from './graph';

const count = (n: number, one: string, many: string) =>
	`${n.toLocaleString('en-GB')} ${n === 1 ? one : many}`;

export const MAX_STEPS = 3;

/** The steps an address asks for, kept within what the server takes. */
export function readSteps(value: string | null): number {
	const steps = Number(value);
	return Number.isInteger(steps) && steps >= 1 && steps <= MAX_STEPS ? steps : 1;
}

export function stepsLabel(steps: number): string {
	return steps === 1 ? '1 step away' : `Up to ${steps} steps away`;
}

/** What is on the map, in one line. */
export function shownLine(
	map: Pick<ConnectionsMapResponse, 'items' | 'connections'>,
	hidden = 0
): string {
	const line = `${count(map.items.length, 'item', 'items')} · ${count(map.connections.length, 'connection', 'connections')}`;
	return hidden === 0 ? line : `${line} · ${hidden.toLocaleString('en-GB')} on their own hidden`;
}

/** What was left out, and how to see it. */
export function leftOutLine(started: boolean, narrowed: boolean): string {
	if (started) {
		return 'There is more than fits, so the furthest are left out. Try fewer steps, or narrow it with a filter.';
	}
	return narrowed
		? 'There is more than fits. Narrow it with a filter, or start from one item.'
		: 'There is more than fits, so these are your most connected items. Search, filter or start from one item to see the others.';
}

/** How many items of each type there are, the most common first: the key to the colours. */
export function typeCounts(
	items: { type: string | null }[]
): { type: string | null; count: number }[] {
	const counts = new Map<string | null, number>();
	for (const { type } of items) counts.set(type, (counts.get(type) ?? 0) + 1);
	return [...counts].map(([type, n]) => ({ type, count: n })).sort((a, b) => b.count - a.count);
}

type RelationshipType = Parameters<typeof groupConnections>[2][number];
type Shown = Pick<ConnectionsMapResponse, 'items' | 'connections'>;

/** An item's connections on the map under one heading, such as "Directed by". */
export interface Reading {
	key: string;
	label: string;
	items: ConnectionsMapItemResponse[];
}

/** Everything the map shows an item joined to, read from its side as its own page would. */
export function readingsOf(
	id: string,
	map: Shown,
	relationships: readonly RelationshipType[]
): Reading[] {
	const byId = new Map(map.items.map((item) => [item.id, item]));
	const own = map.connections.filter((c) => c.source_id === id || c.target_id === id);
	return groupConnections(own, id, relationships).map((group) => ({
		key: group.key,
		label: group.label,
		items: group.edges.flatMap(
			(c) => byId.get(c.source_id === id ? c.target_id : c.source_id) ?? []
		)
	}));
}

/** The words on a line of the map, read from one of its ends: "Signed by, Friend of". */
export function lineName(
	line: Pick<Line, 'source' | 'target' | 'connections'>,
	from: string,
	relationships: readonly RelationshipType[]
): string {
	const edges = line.connections.map((c) => ({
		id: c.id,
		type: c.type,
		source_id: c.forward ? line.source.id : line.target.id,
		target_id: c.forward ? line.target.id : line.source.id
	}));
	return groupConnections(edges, from, relationships)
		.map((group) => group.label)
		.join(', ');
}

/** How many connections an item has, and how many of them are on the map. */
export function connectionsLine(all: number, here: number): string {
	const total = count(all, 'connection', 'connections');
	return here >= all ? total : `${total}, ${here.toLocaleString('en-GB')} shown here`;
}

/** How many of the connections each item has an end of. */
export function connectionsHere(
	connections: { source_id: string; target_id: string }[]
): Map<string, number> {
	const counts = new Map<string, number>();
	for (const { source_id, target_id } of connections) {
		for (const id of [source_id, target_id]) counts.set(id, (counts.get(id) ?? 0) + 1);
	}
	return counts;
}
