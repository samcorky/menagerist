<script lang="ts">
	import type { RunItemResponse } from '$lib/api/client';
	import { failureLine, fillLine } from '$lib/enrichment-runs';
	import { enrichmentSources } from '$lib/enrichment-sources.svelte';
	import ItemNameLink from '$lib/components/item-name-link.svelte';
	import { Button } from '$lib/components/ui/button/index.js';

	// One item a run left for the person: its name, why, and the way to deal with it. The item's
	// own Sources card is where a record is picked.
	let {
		result,
		busy = false,
		ondismiss,
		onapply
	}: {
		result: RunItemResponse;
		busy?: boolean;
		ondismiss?: () => void;
		/** Writes the details found for this item; given only while there are some. */
		onapply?: () => void;
	} = $props();

	let name = $state<string | null>(null);

	const label = (key: string) =>
		enrichmentSources.providers.find((source) => source.key === key)?.label ?? key;
</script>

<li class="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-3">
	<div class="min-w-0 flex-1 basis-56">
		<ItemNameLink itemId={result.item_id} bind:name />
		{#if result.fill.length > 0}
			<p class="text-sm break-words text-muted-foreground">{fillLine(result.fill)}</p>
		{/if}
		{#if result.differs.length > 0}
			<p class="text-sm text-muted-foreground">
				Your sources hold other values for {result.differs.length === 1
					? '1 field'
					: `${result.differs.length} fields`}: review them on the item
			</p>
		{/if}
		{#each result.choose as source (source)}
			<p class="text-sm text-muted-foreground">Several records at {label(source)}: pick one</p>
		{/each}
		{#each result.failed as failure (failure.provider)}
			<p class="text-sm text-muted-foreground">
				{failureLine(failure.provider ? label(failure.provider) : '', failure.reason)}
			</p>
		{/each}
	</div>
	{#if onapply}
		<Button
			variant="outline"
			size="sm"
			class="pointer-coarse:min-h-11"
			aria-label="Fill in {name ?? 'this item'}"
			aria-disabled={busy}
			onclick={() => !busy && onapply()}
		>
			Fill in
		</Button>
	{/if}
	{#if ondismiss}
		<Button
			variant="ghost"
			size="sm"
			class="pointer-coarse:min-h-11"
			aria-label="Dismiss {name ?? 'this item'}"
			aria-disabled={busy}
			onclick={() => !busy && ondismiss()}
		>
			Dismiss
		</Button>
	{/if}
</li>
