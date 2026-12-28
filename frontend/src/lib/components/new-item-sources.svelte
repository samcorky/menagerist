<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { Link as LinkIcon } from '@lucide/svelte';
	import {
		linkItemToRecord,
		listItemSources,
		searchItemCandidates,
		suggestItemMatches,
		type CandidateResponse,
		type ItemSourceResponse,
		type LookupRecordResponse
	} from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import CombinedReviewDialog from '$lib/components/combined-review-dialog.svelte';
	import ReviewDialog from '$lib/components/review-dialog.svelte';
	import CandidateList from '$lib/components/candidate-list.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import { SearchField } from '$lib/components/ui/search-field/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { reviewFor, sameRecords } from '$lib/find-at-sources';
	import { linkedTo, searchStart, withLink } from '$lib/item-sources';
	import { ruleOutRecord } from '$lib/rule-out';
	import { enrichAndAnnounce } from '$lib/enrich-item';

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

	type Offered = { record: CandidateResponse; otherItems: number };
	type Found = {
		searching: boolean;
		records: Offered[];
		failure: string | null;
		all: boolean;
	};

	let sources = $state(untrack(() => initialSources));
	let text = $state(untrack(() => searchStart(itemName)));
	let found = $state<Record<string, Found>>({});
	let same = $state<Record<string, LookupRecordResponse>>({});
	let linkedTitles = $state<Record<string, string>>({});
	// The record being linked or ruled out, at which source; one at a time.
	let linking = $state<{ provider: string; externalId: string } | null>(null);
	let enriching = $state<{ provider: string; externalId: string } | null>(null);
	let ruling = $state<{ provider: string; externalId: string } | null>(null);
	const busy = $derived(linking !== null || enriching !== null || ruling !== null);
	const at = (busy: { provider: string; externalId: string } | null, provider: string) =>
		busy?.provider === provider ? busy.externalId : null;
	let step = $state<'find' | 'review' | 'done'>('find');
	const review = $derived(reviewFor(sources));
	const searching = $derived(Object.values(found).some((f) => f.searching));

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
						records:
							result.data?.records.map((found) => ({
								record: found.record,
								otherItems: found.other_items
							})) ?? [],
						failure: result.data
							? null
							: (networkAwareError(result).description ?? "Couldn't search just now."),
						all: false
					};
				})
		);
	}

	/** Link a record; with `enrich`, fill the item's empty fields at once too, with Undo. */
	async function link(source: ItemSourceResponse, record: CandidateResponse, enrich = false) {
		if (busy) return;
		const pressed = { provider: source.provider, externalId: record.external_id };
		if (enrich) enriching = pressed;
		else linking = pressed;
		const result = await linkItemToRecord({
			path: { item_id: itemId, provider: source.provider },
			body: { external_id: record.external_id }
		});
		// The pressed button shows the work until the item is filled in too.
		const enriched =
			enrich && result.data
				? await enrichAndAnnounce(itemId, withLink(sources, source.provider, result.data), {
						onChanged: onchanged
					})
				: null;
		linking = null;
		enriching = null;
		if (result.error || !result.data) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		sources = withLink(sources, source.provider, result.data);
		linkedTitles[source.provider] = record.title;
		// Enrich links where a shared id is certain, so the other sources are read again.
		if (enriched?.linked.length) {
			const read = await listItemSources({ path: { item_id: itemId } });
			if (read.data) sources = read.data;
		}
		onchanged();
		if (sources.every(linkedTo)) return;
		// A shared id may now name the record at the sources still without one.
		const suggested = await suggestItemMatches({ path: { item_id: itemId } });
		if (suggested.data) same = sameRecords(suggested.data, sources);
	}

	async function notAMatch(source: ItemSourceResponse, record: CandidateResponse) {
		if (busy) return;
		ruling = { provider: source.provider, externalId: record.external_id };
		const kept = await ruleOutRecord(itemId, source.provider, record);
		ruling = null;
		if (!kept) return;
		const result = found[source.provider];
		if (result)
			result.records = result.records.filter((r) => r.record.external_id !== record.external_id);
		if (same[source.provider]?.external_id === record.external_id) delete same[source.provider];
	}

	function handleSubmit(event: SubmitEvent) {
		event.preventDefault();
		void search();
	}

	const closeReview = (open: boolean) => {
		if (!open) step = 'done';
	};
</script>

{#snippet records(source: ItemSourceResponse, offered: Offered[])}
	<CandidateList
		records={offered}
		source={source.provider_label}
		linking={at(linking, source.provider)}
		enriching={at(enriching, source.provider)}
		ruling={at(ruling, source.provider)}
		disabled={busy}
		onlink={(record) => void link(source, record)}
		onlinkandenrich={(record) => void link(source, record, true)}
		onnotamatch={(record) => void notAMatch(source, record)}
	/>
{/snippet}

<ResponsiveDialog.Root open={step === 'find'} onOpenChange={closeReview}>
	<ResponsiveDialog.Content title="Find “{itemName}” at your sources" size="md" pinned>
		<p class="mt-2 text-sm text-muted-foreground">
			Link the record that matches, or close to leave the new item as it is. {note}
		</p>
		<form class="mt-4 flex items-end gap-2" onsubmit={handleSubmit}>
			<div class="min-w-0 flex-1 space-y-1.5">
				<Label for="new-item-search">Search for</Label>
				<SearchField id="new-item-search" bind:value={text} />
			</div>
			<!-- Not held while searching: a new search replaces one still waiting. -->
			<Button type="submit" disabled={text.trim() === ''}>
				{#if searching}
					<Spinner class="size-4" />
					Searching…
				{:else}
					Search
				{/if}
			</Button>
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
								<span class="min-w-0 break-words">
									{linkedTitles[source.provider]
										? `Linked to ${linkedTitles[source.provider]}`
										: 'Linked by a shared id'}
								</span>
							</p>
						{:else}
							{#if known}
								<p class="text-xs text-muted-foreground">Same record as your other links</p>
								{@render records(source, [{ record: known, otherItems: known.item_ids.length }])}
							{/if}
							{#if !result || result.searching}
								<p class="flex items-center gap-2 text-sm text-muted-foreground">
									<Spinner class="size-4" />
									Looking…
								</p>
							{:else if result.failure}
								<p class="text-sm text-destructive">{result.failure}</p>
							{:else}
								{const others = $derived(
									result.records.filter((r) => r.record.external_id !== known?.external_id)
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
