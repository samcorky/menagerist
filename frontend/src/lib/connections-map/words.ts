import type { ConnectionsMapResponse } from '$lib/api/client';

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
export function shownLine(map: Pick<ConnectionsMapResponse, 'items' | 'connections'>): string {
	return `${count(map.items.length, 'item', 'items')} · ${count(map.connections.length, 'connection', 'connections')}`;
}

/** What was left out, and how to see it. */
export function leftOutLine(started: boolean): string {
	return started
		? 'There is more than fits, so the furthest are left out. Try fewer steps, or narrow it with a filter.'
		: 'There is more than fits. Narrow it with a filter, or start from one item.';
}

/** How many items of each type there are, the most common first: the key to the colours. */
export function typeCounts(
	items: { type: string | null }[]
): { type: string | null; count: number }[] {
	const counts = new Map<string | null, number>();
	for (const { type } of items) counts.set(type, (counts.get(type) ?? 0) + 1);
	return [...counts].map(([type, n]) => ({ type, count: n })).sort((a, b) => b.count - a.count);
}
