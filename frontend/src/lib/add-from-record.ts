import { resolve } from '$app/paths';
import { toast } from 'svelte-sonner';
import type { LookupRecordResponse, NodeTypeResponse } from '$lib/api/client';
import { createItemsFromRecords, madeItems, outcomeSummary } from '$lib/create-from-records';

/**
 * Make an item of `type` from a record a source offered, say how it went, and return where the
 * new item opens: with the review of what the source knows about it. Null when nothing was made.
 * The search popup's lookup and the Sources page add a record the same way.
 */
export async function addFromRecord(
	record: LookupRecordResponse,
	provider: string,
	type: NodeTypeResponse
): Promise<string | null> {
	const outcomes = await createItemsFromRecords([record], provider, type.slug);
	const summary = outcomeSummary(outcomes);
	if (summary.ok) toast.success(summary.title);
	else toast.error(summary.title, { description: summary.description });
	const [made] = madeItems(outcomes);
	if (!made) return null;
	return `${resolve('/items/[id]', { id: made.id })}?enrich=${encodeURIComponent(provider)}`;
}
