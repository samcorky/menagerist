<script lang="ts">
	import { Download, LoaderCircle } from '@lucide/svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import IconButton from '$lib/components/icon-button.svelte';
	import type { Query } from '$lib/query/types';
	import ExportFlow from '$lib/components/export-flow.svelte';
	import type { ExportRequest } from '$lib/preset-packs';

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
	let request = $state.raw<ExportRequest | null>(null);

	function save() {
		if (busy) return;
		request = {
			body: query ? { item_query: { ...query } } : { item_ids: ids },
			name: filename
		};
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
<ExportFlow bind:request bind:busy />
