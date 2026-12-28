import { toast } from 'svelte-sonner';
import { undoBulkRun } from '$lib/api/client';
import { errorMessage } from '$lib/api/errors';

const UNDO_TOAST_MS = 10000;

/**
 * Say how many fields an apply filled, offering to undo it from the item's history.
 * `groupId` is the group the apply's changes are in, which are put back together, each only
 * where it has not changed since. `onUndone` runs once the item has been put back. `words` replaces the sentence and can add a
 * Review button for a person who wants to look at what the sources hold.
 */
export function announceApplied(
	itemId: string,
	count: number,
	groupId: string | null | undefined,
	onUndone: () => void,
	words?: { title: string; description?: string; onReview?: () => void }
): void {
	toast.success(words?.title ?? (count === 1 ? 'Filled in 1 field' : `Filled in ${count} fields`), {
		description: words?.description,
		duration: UNDO_TOAST_MS,
		action: groupId ? { label: 'Undo', onClick: () => void undo(groupId, onUndone) } : undefined,
		cancel: words?.onReview ? { label: 'Review', onClick: words.onReview } : undefined
	});
}

async function undo(groupId: string, onUndone: () => void) {
	const result = await undoBulkRun({ path: { bulk_run_id: groupId } });
	if (result.error || !result.data) {
		toast.error("Couldn't undo", { description: errorMessage(result.error) });
		return;
	}
	const { restored, skipped } = tally(result.data.items);
	if (!restored) {
		toast.error("Couldn't undo", {
			description: 'The item has changed since, so it was left as it is.'
		});
		return;
	}
	toast.success('Put back as it was', {
		description: skipped ? 'Some changes were left, as they have changed since.' : undefined
	});
	onUndone();
}

/** How many entries of the group were put back, and how many were left. */
export function tally(items: { restored: string[]; reversed: boolean; skipped: unknown[] }[]) {
	const restored = items.filter((item) => item.restored.length > 0 || item.reversed).length;
	return { restored, skipped: items.some((item) => item.skipped.length > 0) };
}
