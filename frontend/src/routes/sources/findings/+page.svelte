<script lang="ts">
	import { resolve } from '$app/paths';
	import { ArrowRight } from '@lucide/svelte';
	import BackButton from '$lib/components/back-button.svelte';
	import Page from '$lib/components/page.svelte';
	import { runTitle, timeRange } from '$lib/enrichment-runs';
	import { sourcesWaiting } from '$lib/sources-waiting.svelte';

	// What the person's runs left for them (#362): matches to confirm, and details found for
	// items that nothing has written yet. Each row opens its run, where they are worked through.

	let ready = $state(false);

	$effect(() => {
		void sourcesWaiting.refresh().then(() => {
			ready = true;
			// Opening the page is seeing what is on it, so the count beside Sources clears.
			void sourcesWaiting.markSeen();
		});
	});

	const live = $derived(sourcesWaiting.runs.filter((run) => !run.undone_at));
	const matches = $derived(live.filter((run) => run.to_review > 0));
	const fills = $derived(live.filter((run) => run.to_fill > 0));
</script>

<svelte:head>
	<title>Waiting for you - Menagerist</title>
</svelte:head>

{#snippet group(
	title: string,
	hint: string,
	runs: typeof live,
	count: (n: (typeof live)[0]) => number
)}
	{#if runs.length > 0}
		<section aria-label={title} class="flex flex-col gap-2">
			<h2 class="font-medium">{title}</h2>
			<p class="text-sm text-muted-foreground">{hint}</p>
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
									{count(run)}
									{count(run) === 1 ? 'item' : 'items'}
									{#if timeRange(run)}· {timeRange(run)}{/if}
								</span>
							</span>
							<ArrowRight class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
						</a>
					</li>
				{/each}
			</ul>
		</section>
	{/if}
{/snippet}

<Page width="reading" class="gap-5">
	<BackButton fallback={resolve('/sources')} />
	<h1 class="text-2xl font-semibold">Waiting for you</h1>

	{#if ready && matches.length === 0 && fills.length === 0}
		<p class="rounded-xl border bg-card p-5 text-sm text-muted-foreground">
			Nothing is waiting. Matches to confirm and details to fill in show here as linking finds them.
		</p>
	{/if}

	{@render group(
		'Matches to confirm',
		'More than one record could be this item. Choose the right one, or dismiss it.',
		matches,
		(run) => run.to_review
	)}
	{@render group(
		'Ready to fill in',
		'Details the sources found. Nothing is written until you fill them in.',
		fills,
		(run) => run.to_fill
	)}
</Page>
