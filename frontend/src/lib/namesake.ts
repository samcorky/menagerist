import { listNodes, type NodeResponse } from '$lib/api/client';
import { isNamed } from '$lib/connect-create';

/** How many items the search reads: enough that an exact name is among them. */
const READ = 50;

/** The person's item of this type already called this, or null. Ignores case and accents. */
export async function findNamesake(type: string, name: string): Promise<NodeResponse | null> {
	const wanted = name.trim();
	if (!type || !wanted) return null;
	const result = await listNodes({ query: { type, q: wanted, limit: READ } });
	return result.data?.find((item) => isNamed(item, wanted)) ?? null;
}
