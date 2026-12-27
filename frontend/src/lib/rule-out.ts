import { toast } from 'svelte-sonner';
import { rejectMatch, type CandidateResponse } from '$lib/api/client';
import { networkAwareError } from '$lib/api/errors';

/**
 * Say a record at a source is not the item, so no screen offers it for the item again.
 * Toasts either way; true when it was kept.
 */
export async function ruleOutRecord(
	itemId: string,
	provider: string,
	record: Pick<CandidateResponse, 'external_id' | 'title' | 'details'>
): Promise<boolean> {
	const result = await rejectMatch({
		path: { item_id: itemId },
		body: {
			provider,
			external_id: record.external_id,
			title: record.title,
			detail: record.details[0] ?? null
		}
	});
	if (result.error || !result.data) {
		const { title, description } = networkAwareError(result);
		toast.error(title, { description });
		return false;
	}
	toast.success(`${record.title} won't be offered for this item again`);
	return true;
}
