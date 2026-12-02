<script lang="ts">
	import type { EnrichmentProviderResponse } from '$lib/api/client';
	import { creditsFor } from '$lib/about';
	import { cn } from '$lib/utils.js';

	// The notice and logo each source asks for, wherever its records are shown. Nothing when no
	// source asks for one.
	let {
		providers,
		class: className
	}: { providers: readonly EnrichmentProviderResponse[]; class?: string } = $props();

	const credits = $derived(creditsFor([...providers]));
</script>

{#if credits.length > 0}
	<ul
		class={cn(
			'flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted-foreground',
			className
		)}
	>
		{#each credits as credit (credit.key)}
			<li class="flex items-center gap-2">
				{#if credit.logo}
					<span class="rounded px-1 py-0.5 dark:bg-white">
						<img src={credit.logo} alt="{credit.label} logo" class="h-4 w-auto" />
					</span>
				{/if}
				<span>{credit.notice}</span>
			</li>
		{/each}
	</ul>
{/if}
