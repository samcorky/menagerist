<script lang="ts">
	import type { ViewResponse } from '$lib/api/client';
	import SaveNamedDialog from '$lib/components/save-named-dialog.svelte';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import {
		MAX_VIEW_NAME_LENGTH,
		saveView,
		validateViewName,
		type ViewSetup
	} from '$lib/saved-views';

	let {
		open = $bindable(false),
		setup,
		onsaved
	}: {
		open?: boolean;
		/** What the page shows, read when it is saved. */
		setup: () => ViewSetup;
		onsaved: (view: ViewResponse) => void;
	} = $props();

	const uid = $props.id();
	let keepPosition = $state(true);
	const placed = $derived.by(() => {
		const shown = open ? setup() : null;
		return shown?.kind === 'map' && !!shown.position;
	});

	async function save(name: string): Promise<string | null> {
		const shown = setup();
		const saved = await saveView(
			name,
			shown.kind === 'map' && !keepPosition ? { ...shown, position: null } : shown
		);
		if (typeof saved === 'string') return saved;
		open = false;
		onsaved(saved);
		return null;
	}
</script>

<SaveNamedDialog
	bind:open
	title="Save view"
	intro="Keeps this search and how it is shown. It always has the items that match when you open it."
	action="Save view"
	maxlength={MAX_VIEW_NAME_LENGTH}
	validate={validateViewName}
	{save}
>
	{#if placed}
		<div class="flex items-center gap-2 pointer-coarse:min-h-11">
			<Checkbox id="{uid}-position" bind:checked={keepPosition} />
			<Label for="{uid}-position" class="font-normal">
				Open where the map is now, not on every place found
			</Label>
		</div>
	{/if}
</SaveNamedDialog>
