<script lang="ts">
	import { resolve } from '$app/paths';
	import type { Reading } from './words';

	// What an item is joined to on the map, in words: each relationship, then the items it leads to.
	let {
		readings,
		most = Infinity
	}: { readings: Reading[]; /** Items listed of each. */ most?: number } = $props();
</script>

{#each readings as reading (reading.key)}
	<div class="text-sm">
		<p class="text-xs font-medium text-muted-foreground">{reading.label}</p>
		<ul>
			{#each reading.items.slice(0, most) as item, index (index)}
				<li class="break-words">
					<a
						class="underline-offset-4 hover:underline pointer-coarse:inline-block pointer-coarse:py-2"
						href={resolve('/items/[id]', { id: item.id })}
					>
						{item.name}
					</a>
				</li>
			{/each}
			{#if reading.items.length > most}
				<li class="text-muted-foreground">
					and {(reading.items.length - most).toLocaleString('en-GB')} more
				</li>
			{/if}
		</ul>
	</div>
{/each}
