<script lang="ts">
	import { Download, LoaderCircle } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import { errorMessage } from '$lib/api/errors';
	import { Button } from '$lib/components/ui/button/index.js';
	import IconButton from '$lib/components/icon-button.svelte';
	import type { Query } from '$lib/query/types';
	import RoundedDownloadDialog from '$lib/components/rounded-download-dialog.svelte';
	import {
		downloadBundle,
		exportItemsBundle,
		exportItemsMatching,
		presetFilename,
		roundsPlaces,
		type PresetBundle
	} from '$lib/preset-packs';

	// Saves items as a file that imports again, with their types, saved lists and the connections
	// between them. There is no limit on how many.
	let {
		ids = [],
		query,
		filename,
		disabled = false,
		icon = false,
		label,
		class: className = ''
	}: {
		/** The items to export, when the caller already knows them. */
		ids?: string[];
		/** A search instead: the server finds every item it matches. */
		query?: Query;
		/** What the file is called, without its ending. */
		filename: string;
		disabled?: boolean;
		/** Draw only the icon, with the label as its name, for a row of icon buttons. */
		icon?: boolean;
		label: string;
		class?: string;
	} = $props();

	let busy = $state(false);
	let rounded = $state<{ bundle: PresetBundle; filename: string } | null>(null);

	async function save() {
		if (busy) return;
		busy = true;
		try {
			const bundle = query ? await exportItemsMatching(query) : await exportItemsBundle(ids);
			const name = presetFilename(filename);
			if (roundsPlaces(bundle)) rounded = { bundle, filename: name };
			else downloadBundle(bundle, name);
		} catch (error) {
			const description = error instanceof Error ? error.message : errorMessage(error);
			toast.error("Couldn't export", { description });
		} finally {
			busy = false;
		}
	}
</script>

{#snippet face()}
	{#if busy}
		<LoaderCircle class="animate-spin" aria-hidden="true" />
	{:else}
		<Download aria-hidden="true" />
	{/if}
{/snippet}

{#if icon}
	<IconButton
		{label}
		labelOnTouch={false}
		class={className}
		disabled={disabled || busy}
		onclick={save}
	>
		{@render face()}
	</IconButton>
{:else}
	<Button
		variant="outline"
		size="sm"
		class="pointer-coarse:h-11 {className}"
		disabled={disabled || busy}
		onclick={save}
	>
		{@render face()}
		{label}
	</Button>
{/if}
<RoundedDownloadDialog pending={rounded} onClose={() => (rounded = null)} />
