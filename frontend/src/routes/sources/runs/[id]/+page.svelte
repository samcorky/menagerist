<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { untrack } from 'svelte';
	import { toast } from 'svelte-sonner';
	import {
		applyEnrichmentRunFills,
		cancelEnrichmentRun,
		dismissEnrichmentRunItem,
		getEnrichmentRun,
		pauseEnrichmentRun,
		resumeEnrichmentRun,
		undoBulkRun,
		undoEnrichmentRun,
		type RunResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { itemCount } from '$lib/bulk-actions';
	import { tally } from '$lib/undo-enrichment';
	import { enrichmentSources } from '$lib/enrichment-sources.svelte';
	import { sourcesWaiting } from '$lib/sources-waiting.svelte';
	import {
		isMoving,
		isOver,
		madeLinks as linksOf,
		runCounts,
		runPercent,
		runTitle,
		statusWords,
		timeRange,
		waitingToFill
	} from '$lib/enrichment-runs';
	import ListRowSkeleton from '$lib/components/list-row-skeleton.svelte';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import Page from '$lib/components/page.svelte';
	import RunMadeLinks from '$lib/components/run-made-links.svelte';
	import RunReviewItem from '$lib/components/run-review-item.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import BackButton from '$lib/components/back-button.svelte';
	import { Progress } from '$lib/components/ui/progress/index.js';

	// A run in the enrichment queue (#1108): how far it has got, the controls over it, and the
	// items it left for the person.

	const LOOK_AGAIN_MS = 3000;
	const SHOWN = 20;

	const id = $derived(page.params.id ?? '');
	let run = $state<RunResponse | null>(null);
	let missing = $state(false);
	let failed = $state(false);
	let busy = $state(false);
	let confirmUndo = $state(false);
	let shown = $state(SHOWN);
	let seq = 0;

	const review = $derived((run?.results ?? []).filter((result) => result.needs_review));
	const ready = $derived(run ? waitingToFill(run) : []);
	const made = $derived(run ? linksOf(run) : []);
	const madeLinks = $derived((run?.linked ?? 0) > 0);
	// An enrich run makes no links: what it undoes is what it filled in.
	const enriched = $derived(run?.kind === 'enrich' && run.filled > 0);

	$effect(() => {
		void enrichmentSources.load();
	});

	$effect(() => {
		const wanted = id;
		untrack(() => {
			run = null;
			missing = false;
			failed = false;
			confirmUndo = false;
			shown = SHOWN;
			void load(wanted);
		});
	});

	$effect(() => {
		if (!run || !isMoving(run)) return;
		const timer = setTimeout(() => void load(id), LOOK_AGAIN_MS);
		return () => clearTimeout(timer);
	});

	async function load(wanted: string) {
		const mine = ++seq;
		const result = await getEnrichmentRun({ path: { run_id: wanted } });
		if (mine !== seq) return;
		if (result.response?.status === 404) {
			missing = true;
			return;
		}
		if (result.error || !result.data) {
			// A passing fault while watching keeps what is already shown, and tries again.
			if (run) run = { ...run };
			else failed = true;
			return;
		}
		failed = false;
		run = result.data;
	}

	type Answer = { error?: unknown; response?: Response };

	async function act(call: () => Promise<Answer>, done?: () => void) {
		if (busy) return;
		busy = true;
		const result = await call();
		busy = false;
		if (result.error) {
			const detail = result.response ? errorMessage(result.error) : networkAwareError(result).title;
			toast.error(detail);
		} else done?.();
		await load(id);
		void sourcesWaiting.refresh();
	}

	const path = () => ({ path: { run_id: id } });

	/** Writes the details found, for the items given or all still waiting; says what was left. */
	function fillIn(itemIds: string[] | null) {
		void act(async () => {
			const result = await applyEnrichmentRunFills({
				path: { run_id: id },
				body: { item_ids: itemIds }
			});
			if (result.data) {
				const { filled, failed } = result.data;
				toast.success(`Filled in ${itemCount(filled)}`);
				if (failed.length > 0) {
					toast.error(`${itemCount(failed.length)} could not be filled in`, {
						description: failed[0].reason
					});
				}
			}
			return result;
		});
	}

	function undo() {
		void act(
			async () => {
				// Its writes carry the run's id, so the items' history puts them back together.
				if (enriched) {
					const put = await undoBulkRun({ path: { bulk_run_id: id } });
					if (put.error || !put.data) return put;
					const { restored, skipped } = tally(put.data.items);
					const marked = await undoEnrichmentRun(path());
					if (marked.data)
						toast.success(`Put back ${itemCount(restored)}`, {
							description: skipped ? 'Values changed since were kept.' : undefined
						});
					return marked;
				}
				const result = await undoEnrichmentRun(path());
				if (result.data) {
					const count = result.data.removed;
					toast.success(`Removed ${count} ${count === 1 ? 'link' : 'links'}`);
				}
				return result;
			},
			() => (confirmUndo = false)
		);
	}
</script>

<svelte:head>
	<title>{run ? runTitle(run) : 'Run'} - Menagerist</title>
</svelte:head>

<Page width="reading" class="gap-5">
	<BackButton fallback={resolve('/sources')} />

	{#if missing}
		<div class="rounded-xl border bg-card p-5">
			<p class="font-medium">This run isn't there</p>
		</div>
	{:else if failed}
		<LoadFailed what="this run" onretry={() => void load(id)} />
	{:else if !run}
		<div aria-hidden="true"><ListRowSkeleton count={3} /></div>
	{:else}
		<header class="flex flex-col gap-2">
			<h1 class="font-heading text-3xl font-semibold tracking-tight">{runTitle(run)}</h1>
			<p role="status">{statusWords(run)}</p>
			<Progress value={runPercent(run)} aria-label="Progress" />
			<p class="text-sm text-muted-foreground">{runCounts(run)}</p>
			{#if timeRange(run)}
				<p class="text-sm text-muted-foreground" data-testid="run-time">{timeRange(run)}</p>
			{/if}
			{#if run.failure}
				<p role="alert" class="text-sm text-destructive">{run.failure}</p>
			{/if}
		</header>

		<div class="flex flex-wrap gap-2">
			{#if isMoving(run)}
				<Button
					variant="outline"
					aria-disabled={busy}
					onclick={() => void act(() => pauseEnrichmentRun(path()))}
				>
					Pause
				</Button>
			{/if}
			{#if run.status === 'paused'}
				<Button aria-disabled={busy} onclick={() => void act(() => resumeEnrichmentRun(path()))}>
					Resume
				</Button>
			{/if}
			{#if !isOver(run)}
				<Button
					variant="outline"
					aria-disabled={busy}
					onclick={() => void act(() => cancelEnrichmentRun(path()))}
				>
					Cancel run
				</Button>
			{:else if (madeLinks || enriched) && !run.undone_at}
				{#if confirmUndo}
					<Button variant="destructive" aria-disabled={busy} onclick={undo}>
						{enriched ? 'Put back what it filled in' : 'Remove the links it made'}
					</Button>
					<Button variant="ghost" onclick={() => (confirmUndo = false)}>Keep them</Button>
				{:else}
					<Button variant="outline" onclick={() => (confirmUndo = true)}>Undo</Button>
				{/if}
			{/if}
		</div>

		{#if ready.length > 0}
			<section aria-label="Ready to fill in" class="flex flex-col gap-2">
				<div class="flex flex-wrap items-center justify-between gap-2">
					<h2 class="font-medium">Ready to fill in</h2>
					<Button aria-disabled={busy} onclick={() => !busy && fillIn(null)}>
						Fill in {itemCount(ready.length)}
					</Button>
				</div>
				<p class="text-sm text-muted-foreground">
					Each shows what the sources gave when the run looked; filling in checks them again, so a
					value changed at the source since is written as it is now. Only details that are new or
					changed at the source are written, never ones you edited. Each can be undone from the
					item.
				</p>
				<ul class="divide-y overflow-hidden rounded-xl border bg-card">
					{#each ready.slice(0, shown) as result (result.item_id)}
						<RunReviewItem {result} {busy} onapply={() => fillIn([result.item_id])} />
					{/each}
				</ul>
				{#if ready.length > shown}
					<Button variant="ghost" class="self-start" onclick={() => (shown += SHOWN)}>
						Show more ({ready.length - shown})
					</Button>
				{/if}
			</section>
		{/if}
		{#if review.length > 0}
			<section aria-label="Needs you" class="flex flex-col gap-2">
				<h2 class="font-medium">Needs you</h2>
				<ul class="divide-y overflow-hidden rounded-xl border bg-card">
					{#each review.slice(0, shown) as result (result.item_id)}
						<RunReviewItem
							{result}
							{busy}
							ondismiss={() =>
								void act(() =>
									dismissEnrichmentRunItem({ path: { run_id: id, item_id: result.item_id } })
								)}
						/>
					{/each}
				</ul>
				{#if review.length > shown}
					<Button variant="ghost" class="self-start" onclick={() => (shown += SHOWN)}>
						Show more ({review.length - shown})
					</Button>
				{/if}
			</section>
		{:else if isOver(run) && ready.length === 0}
			<p class="text-sm text-muted-foreground">Nothing is waiting for you.</p>
		{/if}
		{#if made.length > 0}
			<RunMadeLinks links={made} removed={!!run.undone_at} />
		{/if}
	{/if}
</Page>
