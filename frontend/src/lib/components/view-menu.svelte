<script lang="ts">
	import { Ellipsis, Pencil, Trash2 } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import type { ViewResponse } from '$lib/api/client';
	import EditViewDialog from '$lib/components/edit-view-dialog.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as DropdownMenu from '$lib/components/ui/dropdown-menu/index.js';
	import { bringBack, removeView } from '$lib/saved-views';

	// What can be done with a saved view, in the list of them and on its own page.
	let {
		view,
		listed = false,
		onchanged,
		ondeleted,
		onrestored
	}: {
		view: ViewResponse;
		/** It is a row of a list, not the page it is on. */
		listed?: boolean;
		onchanged: (view: ViewResponse) => void;
		ondeleted: () => void;
		/** It was deleted here and has been brought back. */
		onrestored: (view: ViewResponse) => void;
	} = $props();

	let editing = $state(false);

	async function remove() {
		// Kept, as this may have gone with the view by the time Undo is pressed.
		const { id, name } = view;
		const back = onrestored;
		if (!(await removeView(id))) {
			toast.error("Couldn't delete the view. Try again.");
			return;
		}
		ondeleted();
		toast.success(`${name} deleted`, {
			action: {
				label: 'Undo',
				onClick: () =>
					void bringBack(id).then((answer) => {
						if (typeof answer === 'string') toast.error(answer);
						else back(answer);
					})
			}
		});
	}
</script>

<DropdownMenu.Root>
	<DropdownMenu.Trigger>
		{#snippet child({ props })}
			<Button
				{...props}
				variant="ghost"
				size="icon"
				class="pointer-coarse:size-11"
				aria-label="Options for {view.name}"
			>
				<Ellipsis aria-hidden="true" />
			</Button>
		{/snippet}
	</DropdownMenu.Trigger>
	<DropdownMenu.Content align="end">
		<DropdownMenu.Item class="pointer-coarse:min-h-11" onSelect={() => (editing = true)}>
			<Pencil aria-hidden="true" />
			Edit name and link
		</DropdownMenu.Item>
		<DropdownMenu.Item
			variant="destructive"
			class="pointer-coarse:min-h-11"
			onSelect={() => void remove()}
		>
			<Trash2 aria-hidden="true" />
			Delete
		</DropdownMenu.Item>
	</DropdownMenu.Content>
</DropdownMenu.Root>

<EditViewDialog bind:open={editing} {view} reread={listed} onsaved={onchanged} />
