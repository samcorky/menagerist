import { toast } from 'svelte-sonner';
import { undoReview } from '$lib/api/client';
import { errorMessage } from '$lib/api/errors';

const UNDO_TOAST_MS = 10000;

/**
 * Say how many fields an apply filled, offering to undo it while the server can.
 * `onUndone` runs once the item has been put back. `words` replaces the sentence and can add a
 * Review button for a person who wants to look at what the sources hold.
 */
export function announceApplied(
	itemId: string,
	count: number,
	undoId: string | null | undefined,
	onUndone: () => void,
	words?: { title: string; description?: string; onReview?: () => void }
): void {
	toast.success(words?.title ?? (count === 1 ? 'Filled in 1 field' : `Filled in ${count} fields`), {
		description: words?.description,
		duration: UNDO_TOAST_MS,
		action: undoId
			? { label: 'Undo', onClick: () => void undo(itemId, undoId, onUndone) }
			: undefined,
		cancel: words?.onReview ? { label: 'Review', onClick: words.onReview } : undefined
	});
}

async function undo(itemId: string, undoId: string, onUndone: () => void) {
	const result = await undoReview({ path: { node_id: itemId }, body: { undo_id: undoId } });
	if (result.error) {
		toast.error("Couldn't undo", {
			description:
				result.response?.status === 409
					? 'The item has changed since, so it was left as it is.'
					: errorMessage(result.error)
		});
		return;
	}
	toast.success('Put back as it was');
	onUndone();
}
