<script lang="ts">
	import { resolve } from '$app/paths';
	import type { ItemImportResultResponse } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button/index.js';

	// What an import that left files out came to, so they are read before moving on.
	let { result, text }: { result: ItemImportResultResponse; text: string } = $props();

	const refused = $derived(result.refused ?? []);
	const more = $derived((result.files_refused ?? 0) - refused.length);
</script>

<p class="text-sm font-medium" role="status">{text}.</p>
{#if refused.length > 0}
	<section class="space-y-1" aria-label="Files left out">
		<h3 class="text-sm font-medium">Files left out</h3>
		<p class="text-xs text-muted-foreground">Everything else was added.</p>
		<ul class="space-y-1 text-sm text-muted-foreground">
			{#each refused as entry, index (index)}
				<li class="break-words">{entry.filename} · {entry.reason}</li>
			{/each}
			{#if more > 0}
				<li>and {more.toLocaleString('en-GB')} more</li>
			{/if}
		</ul>
	</section>
{/if}
<div class="flex justify-end">
	<Button class="pointer-coarse:h-11" href={resolve('/items')}>Go to my items</Button>
</div>
