<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { Link as LinkIcon } from '@lucide/svelte';
	import {
		linkItemToRecord,
		searchItemCandidates,
		suggestItemMatches,
		type CandidateResponse,
		type ItemSourceResponse
	} from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import CombinedReviewDialog from '$lib/components/combined-review-dialog.svelte';
	import ReviewDialog from '$lib/components/review-dialog.svelte';
	import SourceRecordCard from '$lib/components/source-record-card.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { reviewFor, sameRecords } from '$lib/find-at-sources';
	import { linkedTo, searchStart, withLink } from '$lib/item-sources';

	// What each source of a newly created item's type holds under its name, to link the right
	// record at each and go on to fill the item in. Nothing links or fills in by itself, and
	// closing leaves a plain new item. Made afresh for each item.
	let {
		itemId,
		itemName,
		initialSources,
		note = '',
		onchanged
	}: {
		itemId: string;
		itemName: string;
		initialSources: ItemSourceResponse[];
		/** What else to know about where the new item goes next. */
		note?: string;
		/** A source was linked, or the item filled in or put back, so it should be read again. */
		onchanged: () => void;
	} = $props();

	// How many records a source shows before asking for the rest.
	const SHOWN = 3;

	type Found = {
		searching: boolean;
		records: CandidateResponse[];
		failure: string | null;
		all: boolean;
	};

	let sources = $state(untrack(() => initialSources));
	let text = $state(untrack(() => searchStart(itemName)));
	let found = $state<Record<string, Found>>({});
	let same = $state<Record<string, CandidateResponse>>({});
	let linkedTitles = $state<Record<string, string>>({});
	let linking = $state(false);
	let step = $state<'find' | 'review' | 'done'>('find');
	const review = $derived(reviewFor(sources));

	// Only the latest search may land, so a slow answer cannot replace a newer one.
	let requestId = 0;

	onMount(() => void search());

	async function search() {
		const query = text.trim();
		if (!query) return;
		const mine = ++requestId;
		await Promise.all(
			sources
				.filter((source) => !linkedTo(source))
				.map(async ({ provider }) => {
					found[provider] = { searching: true, records: [], failure: null, all: false };
					const result = await searchItemCandidates({
						path: { item_id: itemId },
						body: { provider, text: query }
					});
					if (mine !== requestId) return;
					found[provider] = {
						searching: false,
						records: result.data?.records.map((found) => found.record) ?? [],
						failure: result.data
							? null
							: (networkAwareError(result).description ?? "Couldn't search just now."),
						all: false
					};
				})
		);
	}

	async function link(source: ItemSourceResponse, record: CandidateResponse) {
		if (linking) return;
		linking = true;
		const result = await linkItemToRecord({
			path: { item_id: itemId, provider: source.provider },
			body: { external_id: record.external_id }
		});
		linking = false;
		if (result.error || !result.data) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		sources = withLink(sources, source.provider, result.data);
		linkedTitles[source.provider] = record.title;
		onchanged();
		if (sources.every(linkedTo)) return;
		// A shared id may now name the record at the sources still without one.
		const suggested = await suggestItemMatches({ path: { item_id: itemId } });
		if (suggested.data) same = sameRecords(suggested.data, sources);
	}

	function handleSubmit(event: SubmitEvent) {
		event.preventDefault();
		void search();
	}

	const closeReview = (open: boolean) => {
		if (!open) step = 'done';
	};
</script>

{#snippet records(source: ItemSourceResponse, candidates: CandidateResponse[])}
	<ul class="divide-y overflow-hidden rounded-xl border">
		{#each candidates as candidate (candidate.external_id)}
			<li>
				<SourceRecordCard
					{candidate}
					withPictures={candidates.some((other) => other.image_url !== null)}
					source={source.provider_label}
				>
					{#snippet action({ describedby })}
						<button
							type="button"
							class="shrink-0 rounded-md border px-3 py-1.5 text-sm font-medium after:absolute after:inset-0 focus-visible:outline-2 disabled:opacity-60 pointer-coarse:min-h-11"
							aria-label="Link {candidate.title}"
							aria-describedby={describedby}
							disabled={linking}
							onclick={() => void link(source, candidate)}
						>
							Link
						</button>
					{/snippet}
				</SourceRecordCard>
			</li>
		{/each}
	</ul>
{/snippet}

<ResponsiveDialog.Root open={step === 'find'} onOpenChange={closeReview}>
	<ResponsiveDialog.Content title="Find “{itemName}” at your sources" size="md" pinned>
		<p class="mt-2 text-sm text-muted-foreground">
			Link the record that matches, or close to leave the new item as it is. {note}
		</p>
		<form class="mt-4 flex items-end gap-2" onsubmit={handleSubmit}>
			<div class="min-w-0 flex-1 space-y-1.5">
				<Label for="new-item-search">Search for</Label>
				<Input id="new-item-search" type="search" bind:value={text} />
			</div>
			<Button type="submit" disabled={text.trim() === ''}>Search</Button>
		</form>

		<ResponsiveDialog.Body aria-live="polite">
			<div class="space-y-4">
				{#each sources as source (source.provider)}
					{const result = $derived(found[source.provider])}
					{const known = $derived(same[source.provider])}
					<section aria-label={source.provider_label} class="space-y-1.5">
						<h3 class="text-sm font-medium">{source.provider_label}</h3>
						{#if linkedTo(source)}
							<p class="flex items-center gap-2 text-sm">
								<LinkIcon class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
								<span class="min-w-0 break-words">Linked to {linkedTitles[source.provider]}</span>
							</p>
						{:else}
							{#if known}
								<p class="text-xs text-muted-foreground">Same record as your other links</p>
								{@render records(source, [known])}
							{/if}
							{#if !result || result.searching}
								<p class="text-sm text-muted-foreground">Looking…</p>
							{:else if result.failure}
								<p class="text-sm text-destructive">{result.failure}</p>
							{:else}
								{const others = $derived(
									result.records.filter((r) => r.external_id !== known?.external_id)
								)}
								{#if others.length > 0}
									{@render records(source, result.all ? others : others.slice(0, SHOWN))}
									{#if !result.all && others.length > SHOWN}
										<Button
											variant="ghost"
											size="sm"
											class="pointer-coarse:min-h-11"
											aria-label="Show {others.length - SHOWN} more from {source.provider_label}"
											onclick={() => (result.all = true)}
										>
											Show {others.length - SHOWN} more
										</Button>
									{/if}
								{:else if !known}
									<p class="text-sm text-muted-foreground">
										Nothing found. {source.search_hint ??
											'Try a different spelling or fewer words.'}
									</p>
								{/if}
							{/if}
						{/if}
						{#if source.attribution}
							<p class="text-xs text-muted-foreground">{source.attribution}</p>
						{/if}
					</section>
				{/each}
			</div>
		</ResponsiveDialog.Body>
		<ResponsiveDialog.Footer class="justify-end gap-2">
			<Button type="button" variant="outline" onclick={() => (step = 'done')}>
				{review ? 'Done' : 'Skip'}
			</Button>
			{#if review}
				<Button type="button" onclick={() => (step = 'review')}>Fill in</Button>
			{/if}
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

{#if review === 'combined'}
	<CombinedReviewDialog
		open={step === 'review'}
		{itemId}
		onOpenChange={closeReview}
		onChanged={onchanged}
	/>
{:else if review}
	<ReviewDialog
		open={step === 'review'}
		{itemId}
		provider={review.source.provider}
		providerLabel={review.source.provider_label}
		onOpenChange={closeReview}
		onChanged={onchanged}
	/>
{/if}
