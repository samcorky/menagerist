<script lang="ts">
	import { ArrowRight, ChevronDown, Plus } from '@lucide/svelte';
	import type { NodeTypeResponse } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import * as DropdownMenu from '$lib/components/ui/dropdown-menu/index.js';
	import type { RecordAction } from '$lib/lookup-view';

	// The one action a record from a source gets, drawn at the end of its card: open the item that
	// already matches it, add it as an item of a type, or nothing when no type can take it. When
	// several types can take it, the person picks which. Unless told not to, the button stretches over the whole card
	// (`after:absolute after:inset-0`), so the card is the click target while the link to the
	// source stays a link of its own.
	let {
		action,
		title,
		types,
		describedby,
		stretch = true,
		busy = false,
		working = false,
		onopen,
		onadd
	}: {
		action: RecordAction;
		/** The record's title, to name the button for. */
		title: string;
		/** The person's item types, to name the ones that can take the record. */
		types: readonly NodeTypeResponse[];
		describedby: string;
		/** Whether the button covers the whole card; not where the card opens a page. */
		stretch?: boolean;
		/** Some record is being added, so none can be. */
		busy?: boolean;
		/** This record is the one being added. */
		working?: boolean;
		onopen: (itemId: string) => void;
		onadd: (type: NodeTypeResponse) => void;
	} = $props();

	const candidates = $derived(
		action.kind === 'add'
			? action.typeIds.flatMap((id) => types.find((type) => type.id === id) ?? [])
			: []
	);
	const stretched = $derived(
		stretch ? 'after:absolute after:inset-0 pointer-coarse:min-h-11' : 'pointer-coarse:min-h-11'
	);
</script>

{#if action.kind === 'open'}
	<Button
		variant="outline"
		size="sm"
		class={stretched}
		aria-describedby={describedby}
		aria-label="Open {title}"
		onclick={() => onopen(action.itemId)}
	>
		Open
		<ArrowRight class="size-4" aria-hidden="true" />
	</Button>
{:else if candidates.length === 1}
	<Button
		variant="outline"
		size="sm"
		class={stretched}
		aria-describedby={describedby}
		aria-label="Add {title} as {candidates[0].label}"
		aria-disabled={busy}
		aria-busy={working}
		onclick={() => !busy && onadd(candidates[0])}
	>
		{#if working}
			<Spinner class="size-4" />
			Adding…
		{:else}
			<Plus class="size-4" aria-hidden="true" />
			Add as {candidates[0].label}
		{/if}
	</Button>
{:else if candidates.length > 1}
	<DropdownMenu.Root>
		<DropdownMenu.Trigger>
			{#snippet child({ props })}
				<Button
					{...props}
					variant="outline"
					size="sm"
					class={stretched}
					aria-describedby={describedby}
					aria-label="Add {title} as…"
					aria-disabled={busy}
					aria-busy={working}
				>
					{#if working}
						<Spinner class="size-4" />
						Adding…
					{:else}
						<Plus class="size-4" aria-hidden="true" />
						Add as…
						<ChevronDown class="size-4" aria-hidden="true" />
					{/if}
				</Button>
			{/snippet}
		</DropdownMenu.Trigger>
		<DropdownMenu.Content align="end">
			{#each candidates as type (type.id)}
				<DropdownMenu.Item onSelect={() => !busy && onadd(type)}>{type.label}</DropdownMenu.Item>
			{/each}
		</DropdownMenu.Content>
	</DropdownMenu.Root>
{/if}
