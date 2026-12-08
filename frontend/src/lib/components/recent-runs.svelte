<script lang="ts">
	import { resolve } from '$app/paths';
	import { ArrowRight } from '@lucide/svelte';
	import { listEnrichmentRuns, type RunSummaryResponse } from '$lib/api/client';
	import { runCounts, runTitle, statusWords, timeRange } from '$lib/enrichment-runs';

	// The person's latest runs, so one started earlier can be found again. Nothing is drawn
	// until there is one, and a failed read only hides it.
	const MOST = 5;
	let runs = $state<RunSummaryResponse[]>([]);

	$effect(() => {
		void listEnrichmentRuns({ query: { limit: MOST } }).then((result) => {
			runs = result.data ?? [];
		});
	});
</script>

{#if runs.length > 0}
	<section aria-label="Recent linking" class="flex flex-col gap-2">
		<h2 class="font-medium">Recent linking</h2>
		<ul class="divide-y overflow-hidden rounded-xl border bg-card">
			{#each runs as run (run.id)}
				<li>
					<a
						href={resolve('/sources/runs/[id]', { id: run.id })}
						class="flex items-center gap-3 px-3 py-3 hover:bg-accent focus-visible:bg-accent"
					>
						<span class="min-w-0 flex-1">
							<span class="block text-sm font-medium">{runTitle(run)}</span>
							<span class="block text-xs text-muted-foreground">
								{statusWords(run)} · {runCounts(run)}
							</span>
							{#if timeRange(run)}
								<span class="block text-xs text-muted-foreground">{timeRange(run)}</span>
							{/if}
						</span>
						<ArrowRight class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
					</a>
				</li>
			{/each}
		</ul>
	</section>
{/if}
