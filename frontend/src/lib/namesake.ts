import { listNodes, type NodeResponse } from '$lib/api/client';
import { isNamed } from '$lib/connect-create';
import { foldText } from '$lib/fold-text';

/** How many items the search reads: enough that an exact name is among them. */
const READ = 50;

/** A name this like the text is a lookalike. The server's own bar is the same or higher. */
const LIKE = 0.4;

async function read(type: string, wanted: string): Promise<NodeResponse[]> {
	const result = await listNodes({ query: { type, q: wanted, limit: READ } });
	return result.data ?? [];
}

/** The person's item of this type already called this, or null. Ignores case and accents. */
export async function findNamesake(type: string, name: string): Promise<NodeResponse | null> {
	const wanted = name.trim();
	if (!type || !wanted) return null;
	return (await read(type, wanted)).find((item) => isNamed(item, wanted)) ?? null;
}

function trigrams(text: string): Set<string> {
	const found = new Set<string>();
	for (const word of foldText(text).split(/[^\p{L}\p{N}]+/u)) {
		if (!word) continue;
		const padded = `  ${word} `;
		for (let at = 0; at + 3 <= padded.length; at += 1) found.add(padded.slice(at, at + 3));
	}
	return found;
}

/**
 * Whether `name` is spelt much like `wanted`: the share of the text's trigrams the name holds.
 * The server found the item by a close name, a description or a field value; this keeps the
 * last two from being called a lookalike.
 */
export function looksLike(name: string, wanted: string): boolean {
	const want = trigrams(wanted);
	if (want.size === 0) return false;
	const has = trigrams(name);
	let shared = 0;
	for (const gram of want) if (has.has(gram)) shared += 1;
	return shared / want.size >= LIKE;
}

/**
 * The item to warn of: one called exactly this, else one called something like it (a typo:
 * "Dun" for "Dune"). Whether it is exact says which words to use. Null when there is neither.
 */
export async function findSimilar(
	type: string,
	name: string
): Promise<{ item: NodeResponse; exact: boolean } | null> {
	const wanted = name.trim();
	if (!type || !wanted) return null;
	const items = await read(type, wanted);
	const exact = items.find((item) => isNamed(item, wanted));
	if (exact) return { item: exact, exact: true };
	const close = items.find(
		(item) => !foldText(item.name).includes(foldText(wanted)) && looksLike(item.name, wanted)
	);
	return close ? { item: close, exact: false } : null;
}
