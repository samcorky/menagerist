<script lang="ts">
	import { FileDown, Loader2 } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import { fetchAndAttachMedia } from '$lib/api/generated';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { Button } from '$lib/components/ui/button/index.js';

	let {
		itemId,
		field,
		label,
		onsaved
	}: {
		/** The item whose link field it is. */
		itemId: string;
		/** The link field's key; the server reads the address from the item. */
		field: string;
		/** The field's label, for the button's accessible name. */
		label: string;
		/** Called once the copy is in the item's Files. */
		onsaved: () => void;
	} = $props();

	let busy = $state(false);

	async function save() {
		busy = true;
		const result = await fetchAndAttachMedia({ body: { target_id: itemId, field } });
		busy = false;
		if (result.error) {
			toast.error("Couldn't save a copy", {
				description: result.response ? errorMessage(result.error) : networkAwareError(result).title
			});
			return;
		}
		toast.success('Saved a copy to Files');
		onsaved();
	}
</script>

<Button
	variant="outline"
	size="sm"
	class="pointer-coarse:min-h-11"
	disabled={busy}
	aria-label={`Save a copy of ${label} to Files`}
	onclick={save}
>
	{#if busy}
		<Loader2 class="size-4 animate-spin" aria-hidden="true" />
		Saving…
	{:else}
		<FileDown class="size-4" aria-hidden="true" />
		Save a copy
	{/if}
</Button>
