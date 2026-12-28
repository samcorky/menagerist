import { toast } from 'svelte-sonner';
import { enrichItem, type EnrichNowResponse, type ItemSourceResponse } from '$lib/api/client';
import { networkAwareError } from '$lib/api/errors';
import { enrichSummary } from '$lib/item-sources';
import { announceApplied } from '$lib/undo-enrichment';

/**
 * Enrich an item at once: link where a shared id is certain and fill its empty fields from its
 * linked sources, then say what happened, with Undo when something was filled. `onChanged` runs
 * once the item has changed (or been put back), and `onReview` adds a Review button. Nothing is
 * said when `shown` reports the item is no longer on screen. Null when the request failed.
 */
export async function enrichAndAnnounce(
	itemId: string,
	sources: ItemSourceResponse[],
	{
		onChanged,
		onReview,
		shown = () => true
	}: { onChanged: () => void; onReview?: () => void; shown?: () => boolean }
): Promise<EnrichNowResponse | null> {
	const result = await enrichItem({ path: { item_id: itemId } });
	if (!shown()) return result.data ?? null;
	if (result.error || !result.data) {
		const { title, description } = networkAwareError(result);
		toast.error(title, { description });
		return null;
	}
	// It may have linked sources, so what is shown and what each gave are read again.
	onChanged();
	const words = enrichSummary(result.data, sources);
	if (result.data.outcome === 'filled') {
		announceApplied(itemId, result.data.applied.length, result.data.group_id, onChanged, {
			...words,
			onReview
		});
	} else {
		toast.info(words.title, {
			description: words.description,
			cancel: onReview ? { label: 'Review', onClick: onReview } : undefined
		});
	}
	return result.data;
}
