<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { toast } from 'svelte-sonner';
	import { startEnrichmentRun } from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import { itemCount } from '$lib/bulk-actions';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';

	// Starting a run is the person's yes to every link it makes (#1108), so say what it will do.
	let {
		open,
		ids,
		onOpenChange,
		ondone
	}: {
		open: boolean;
		ids: string[];
		onOpenChange: (open: boolean) => void;
		ondone: () => void;
	} = $props();

	let sending = $state(false);

	async function start() {
		if (sending) return;
		sending = true;
		const result = await startEnrichmentRun({ body: { kind: 'link', item_ids: ids } });
		sending = false;
		if (result.error || !result.data) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		ondone();
		onOpenChange(false);
		void goto(resolve('/sources/runs/[id]', { id: result.data.id }));
	}
</script>

<ResponsiveDialog.Root {open} onOpenChange={(value) => !sending && onOpenChange(value)}>
	<ResponsiveDialog.Content title="Link {itemCount(ids.length)} to sources">
		<div class="mt-4 space-y-3 text-sm">
			<p>
				Each item is linked to its type's other sources wherever a shared id gives exactly one
				record. Anything less certain is left for you to pick.
			</p>
			<p class="text-muted-foreground">
				It works in the background, changes no values on your items, never replaces a link, and can
				be undone. An item needs one link already to go on.
			</p>
			<div class="flex justify-end gap-2">
				<Button type="button" variant="outline" onclick={() => onOpenChange(false)}>Cancel</Button>
				<Button type="button" disabled={sending} onclick={() => void start()}>
					{sending ? 'Starting…' : 'Start linking'}
				</Button>
			</div>
		</div>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
