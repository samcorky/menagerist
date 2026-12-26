/** The list with the entry at `index` swapped with its neighbour, or null when it cannot go that way. */
export function swapped<T>(list: readonly T[], index: number, by: -1 | 1): T[] | null {
	const to = index + by;
	if (index < 0 || index >= list.length || to < 0 || to >= list.length) return null;
	const next = [...list];
	[next[index], next[to]] = [next[to], next[index]];
	return next;
}
