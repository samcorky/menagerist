<script lang="ts">
	import { resolve } from '$app/paths';
	import { getNode, type RunItemResponse } from '$lib/api/client';
	import { failureLine } from '$lib/enrichment-runs';
	import { enrichmentSources } from '$lib/enrichment-sources.svelte';
	import { Button } from '$lib/components/ui/button/index.js';

	// One item a run left for the person: its name, why, and the way to deal with it. The item's
	// own Sources card is where a record is picked.
	let {
		result,
		busy = false,
		ondismiss
	}: {
		result: RunItemResponse;
		busy?: boolean;
		ondismiss: () => void;
	} = $props();

	let name = $state<string | null>(null);

	$effect(() => {
		const id = result.item_id;
		void getNode({ path: { node_id: id } }).then((found) => {
			if (id === result.item_id) name = found.data?.name ?? 'An item that is no longer there';
		});
	});

	const label = (key: string) =>
		enrichmentSources.providers.find((source) => source.key === key)?.label ?? key;
</script>

<li class="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-3">
	<div class="min-w-0 flex-1 basis-56">
		<a
			href={resolve('/items/[id]', { id: result.item_id })}
			class="font-medium break-words underline-offset-4 hover:underline"
		>
			{name ?? 'Loading…'}
		</a>
		{#each result.choose as source (source)}
			<p class="text-sm text-muted-foreground">Several records at {label(source)}: pick one</p>
		{/each}
		{#each result.failed as failure (failure.provider)}
			<p class="text-sm text-muted-foreground">
				{failureLine(failure.provider ? label(failure.provider) : '', failure.reason)}
			</p>
		{/each}
	</div>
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
</li>
