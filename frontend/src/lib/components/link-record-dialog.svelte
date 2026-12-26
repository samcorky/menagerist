<script module lang="ts">
	// What was last searched for at each source, per item, so reopening the dialog picks up
	// where the person left off instead of starting again from the item's name.
	const lastSearched: Record<string, string> = {};
</script>

<script lang="ts">
	import { untrack } from 'svelte';
	import { toast } from 'svelte-sonner';
	import {
		linkItemToRecord,
		listRejectedMatches,
		lookUpSourceRecord,
		rejectMatch,
		restoreMatch,
		searchItemCandidates,
		suggestItemMatches,
		type CandidateResponse,
		type FoundCandidateResponse,
		type ItemSourceLinkResponse,
		type ItemSourceResponse,
		type RejectedMatchResponse
	} from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import SourceRecordCard from '$lib/components/source-record-card.svelte';
	import { recognised, searchLabel, searchStart } from '$lib/item-sources';

	// Find the record at a source that an item is, and remember the match. The search starts from
	// the item's name; picking a result links it. Nothing on the item changes.
	let {
		open,
		itemId,
		itemName,
		source,
		mode = 'link',
		linkedElsewhere = false,
		onOpenChange,
		onLinked,
		onChosen
	}: {
		open: boolean;
		itemId: string;
		itemName: string;
		source: ItemSourceResponse;
		onOpenChange: (open: boolean) => void;
		/** `link` remembers the match; `choose` only picks a record to look at. */
		mode?: 'link' | 'choose';
		/** Whether the item is linked at another source, so a shared id may name the record here. */
		linkedElsewhere?: boolean;
		onLinked?: (provider: string, link: ItemSourceLinkResponse) => void;
		onChosen?: (candidate: CandidateResponse) => void;
	} = $props();

	let text = $state('');
	let results = $state<FoundCandidateResponse[] | null>(null);
	// Whether the source has more after the results shown, and a page of them being read.
	let hasMore = $state(false);
	let loadingMore = $state(false);
	// The record a shared id says is the same as the item's other links (#1107).
	let same = $state<CandidateResponse | null>(null);
	const others = $derived(
		(results ?? []).filter((found) => found.record.external_id !== same?.external_id)
	);
	let searching = $state(false);
	let linking = $state<string | null>(null);
	// The records the person has said are not this item, kept so they can be offered again.
	let ruledOut = $state<RejectedMatchResponse[]>([]);
	let ruling = $state(false);
	const choiceWord = 'Choose';
	let failure = $state<string | null>(null);

	// Before a match is made it can be looked at: the record picked, and what its page says.
	let picked = $state<CandidateResponse | null>(null);
	let summary = $state<string | null | undefined>(undefined);
	let previewFailed = $state(false);
	let previewId = 0;
	// What the box holds when it is a pasted ISBN or a link, said back so it is clearly understood.
	const understood = $derived(recognised(text, source));

	// Only the latest search may land, so a slow answer cannot replace a newer one.
	let requestId = 0;
	let sameId = 0;

	// Each opening starts from the item's name and searches at once.
	// What the search reads is not tracked, so typing does not start another one.
	$effect(() => {
		if (!open) return;
		untrack(() => {
			text = lastSearched[rememberKey()] ?? searchStart(itemName);
			picked = null;
			results = null;
			hasMore = false;
			failure = null;
			if (text) void search();
			ruledOut = [];
			if (mode === 'link') void loadRuledOut();
			same = null;
			if (linkedElsewhere) void findSame();
		});
	});

	const rememberKey = () => `${itemId}:${source.provider}`;

	async function loadRuledOut() {
		const result = await listRejectedMatches({ path: { item_id: itemId } });
		ruledOut = (result.data ?? []).filter((one) => one.provider === source.provider);
	}

	/** Say the record is not the item: it goes from the results and is not offered again. */
	async function ruleOut(candidate: CandidateResponse) {
		ruling = true;
		const result = await rejectMatch({
			path: { item_id: itemId },
			body: {
				provider: source.provider,
				external_id: candidate.external_id,
				title: candidate.title,
				detail: candidate.details[0] ?? null
			}
		});
		ruling = false;
		if (result.error || !result.data) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		backToResults();
		results = (results ?? []).filter((found) => found.record.external_id !== candidate.external_id);
		if (same?.external_id === candidate.external_id) same = null;
		await loadRuledOut();
		toast.success(`${candidate.title} won't be offered for this item again`);
	}

	/** Take back ruling a record out, and search again so it can come back. */
	async function offerAgain(rejection: RejectedMatchResponse) {
		const result = await restoreMatch({
			path: { item_id: itemId, rejection_id: rejection.id }
		});
		if (result.error) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		await loadRuledOut();
		if (text.trim()) void search();
	}

	/** Opening the dialog is the person asking, so the sources may be asked by shared id. */
	async function findSame() {
		const mine = ++sameId;
		const result = await suggestItemMatches({ path: { item_id: itemId } });
		if (mine !== sameId) return;
		// A source that cannot be asked this way leaves the search as it was.
		const found = result.data?.find((group) => group.provider === source.provider);
		same = found && !found.failure && found.records.length === 1 ? found.records[0] : null;
	}

	async function search() {
		const query = text.trim();
		if (!query) return;
		lastSearched[rememberKey()] = query;
		const mine = ++requestId;
		searching = true;
		loadingMore = false;
		failure = null;
		const result = await searchItemCandidates({
			path: { item_id: itemId },
			body: { provider: source.provider, text: query }
		});
		if (mine !== requestId) return;
		searching = false;
		if (result.error || !result.data) {
			results = null;
			hasMore = false;
			failure = networkAwareError(result).description ?? "Couldn't search just now.";
			return;
		}
		results = result.data.records;
		hasMore = result.data.has_more;
	}

	/** The page after the ones shown, added below them. */
	async function showMore() {
		const query = lastSearched[rememberKey()];
		if (!query || !results || loadingMore) return;
		const mine = requestId;
		const shown = results;
		loadingMore = true;
		const result = await searchItemCandidates({
			path: { item_id: itemId },
			body: { provider: source.provider, text: query, offset: shown.length }
		});
		// A newer search has replaced these results, so this page no longer belongs to them.
		if (mine !== requestId) return;
		loadingMore = false;
		if (result.error || !result.data) {
			toast.error(networkAwareError(result).title);
			return;
		}
		const have = new Set(shown.map((found) => found.record.external_id));
		results = [
			...shown,
			...result.data.records.filter((found) => !have.has(found.record.external_id))
		];
		hasMore = result.data.has_more;
	}

	/** Choosing a record to link opens a short look at it first; choosing one to enrich goes on. */
	async function choose(candidate: CandidateResponse) {
		if (mode === 'choose') {
			onOpenChange(false);
			onChosen?.(candidate);
			return;
		}
		picked = candidate;
		summary = undefined;
		previewFailed = false;
		const mine = ++previewId;
		const result = await lookUpSourceRecord({
			path: { provider: source.provider, kind: source.kind, external_id: candidate.external_id }
		});
		if (mine !== previewId) return;
		if (result.error || !result.data) {
			previewFailed = true;
			summary = null;
			return;
		}
		summary = result.data.summary;
	}

	async function link(candidate: CandidateResponse) {
		linking = candidate.external_id;
		const result = await linkItemToRecord({
			path: { item_id: itemId, provider: source.provider },
			body: { external_id: candidate.external_id }
		});
		linking = null;
		if (result.error || !result.data) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		onOpenChange(false);
		onLinked?.(source.provider, result.data);
		toast.success(`Linked to ${candidate.title}`);
	}

	/** Back from the look at one record to the results it was picked from. */
	function backToResults() {
		previewId++;
		picked = null;
	}

	/** Arrow keys move through the results from the search box and between results. */
	function handleKeys(event: KeyboardEvent) {
		if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
		const buttons = [
			...(event.currentTarget as HTMLElement).querySelectorAll<HTMLElement>('[data-choice]')
		];
		if (buttons.length === 0) return;
		const at = buttons.indexOf(document.activeElement as HTMLElement);
		const next = event.key === 'ArrowDown' ? at + 1 : at - 1;
		const target = buttons[Math.min(Math.max(next, 0), buttons.length - 1)];
		event.preventDefault();
		target?.focus();
	}

	function handleSubmit(event: SubmitEvent) {
		event.preventDefault();
		void search();
	}
</script>

{#snippet choices(found: { record: CandidateResponse; other_items?: number }[])}
	<ul class="divide-y overflow-hidden rounded-xl border">
		{#each found as { record: candidate, other_items } (candidate.external_id)}
			<li>
				<SourceRecordCard
					{candidate}
					withPictures={found.some((one) => one.record.image_url !== null)}
					source={source.provider_label}
					alsoMatched={other_items ?? 0}
				>
					{#snippet action({ describedby })}
						{const label = $derived(choiceWord)}
						<button
							type="button"
							class="shrink-0 rounded-md border px-3 py-1.5 text-sm font-medium after:absolute after:inset-0 focus-visible:outline-2 disabled:opacity-60 pointer-coarse:min-h-11"
							aria-label="{choiceWord} {candidate.title}"
							aria-describedby={describedby}
							data-choice
							disabled={linking !== null}
							onclick={() => void choose(candidate)}
						>
							{label}
						</button>
					{/snippet}
				</SourceRecordCard>
			</li>
		{/each}
	</ul>
{/snippet}

{#snippet preview(candidate: CandidateResponse)}
	<section aria-label="Look at {candidate.title}" class="space-y-3">
		<div class="overflow-hidden rounded-xl border">
			<SourceRecordCard
				{candidate}
				withPictures={candidate.image_url !== null}
				source={source.provider_label}
			/>
		</div>
		{#if summary === undefined}
			<p class="text-sm text-muted-foreground">Looking…</p>
		{:else if summary}
			<p class="text-sm break-words text-foreground/90">{summary}</p>
		{:else if previewFailed}
			<p class="text-sm text-muted-foreground">
				Couldn't read more about this record just now. You can still link it.
			</p>
		{/if}
		<div class="flex flex-wrap justify-end gap-2">
			<Button type="button" variant="outline" disabled={linking !== null} onclick={backToResults}>
				Back to the results
			</Button>
			<Button
				type="button"
				variant="outline"
				disabled={linking !== null || ruling}
				onclick={() => void ruleOut(candidate)}
			>
				Not a match
			</Button>
			<Button type="button" disabled={linking !== null} onclick={() => void link(candidate)}>
				{linking === candidate.external_id ? 'Linking…' : 'Link this one'}
			</Button>
		</div>
	</section>
{/snippet}

<ResponsiveDialog.Root {open} {onOpenChange}>
	<ResponsiveDialog.Content
		title={mode === 'choose'
			? `Find the record at ${source.provider_label}`
			: `Link to a record at ${source.provider_label}`}
		size="md"
		pinned
	>
		<form class="mt-4 flex items-end gap-2" onsubmit={handleSubmit}>
			<div class="min-w-0 flex-1 space-y-1.5">
				<Label for="link-record-text">{searchLabel(source.kind_label)}</Label>
				<Input
					id="link-record-text"
					type="search"
					bind:value={text}
					onkeydown={(event) => {
						if (event.key !== 'ArrowDown') return;
						const first = document.querySelector<HTMLElement>('[data-choice]');
						if (!first) return;
						event.preventDefault();
						first.focus();
					}}
					aria-describedby={source.search_hint ? 'link-record-hint' : undefined}
				/>
			</div>
			<Button type="submit" disabled={searching || text.trim() === ''}>
				{searching ? 'Searching…' : 'Search'}
			</Button>
		</form>

		{#if understood}
			<p data-testid="recognised" class="mt-1.5 text-xs text-foreground/80">
				{searching ? 'Looking up' : 'Recognised'}
				{understood}
			</p>
		{:else if source.search_hint}
			<p id="link-record-hint" class="mt-1.5 text-xs text-muted-foreground">
				{source.search_hint}
			</p>
		{/if}

		<ResponsiveDialog.Body aria-live="polite" onkeydown={handleKeys}>
			{#if picked}
				{@render preview(picked)}
			{:else}
				{#if same}
					<section aria-label="Same record as your other links" class="mb-4 space-y-1.5">
						<h3 class="text-sm font-medium">Same record as your other links</h3>
						{@render choices([{ record: same }])}
					</section>
				{/if}
				{#if failure}
					<p class="text-sm text-destructive">{failure}</p>
					<Button variant="outline" size="sm" class="mt-2" onclick={() => void search()}>
						Try again
					</Button>
				{:else if searching}
					<p class="text-sm text-muted-foreground">Looking…</p>
				{:else if results !== null && results.length === 0 && !same}
					<p class="text-sm text-muted-foreground">
						Nothing found at {source.provider_label}. Try a different spelling or fewer words{source.search_hint
							? `. ${source.search_hint}`
							: ''}
					</p>
				{:else if others.length > 0}
					{@render choices(others)}
					{#if hasMore}
						<Button
							variant="ghost"
							size="sm"
							class="mt-2 pointer-coarse:min-h-11"
							disabled={loadingMore}
							onclick={() => void showMore()}
						>
							{loadingMore ? 'Looking…' : 'Show more'}
						</Button>
					{/if}
					<Button
						variant="ghost"
						size="sm"
						class="mt-2 text-muted-foreground pointer-coarse:min-h-11"
						onclick={() => onOpenChange(false)}
					>
						None of these
					</Button>
				{/if}
			{/if}
			{#if ruledOut.length > 0 && !picked}
				<details class="mt-4 rounded-xl border px-3 py-2 text-sm" data-testid="ruled-out">
					<summary class="cursor-pointer font-medium pointer-coarse:min-h-11">
						Ruled out for this item ({ruledOut.length})
					</summary>
					<ul class="mt-2 divide-y">
						{#each ruledOut as rejection (rejection.id)}
							<li class="flex items-center justify-between gap-3 py-2">
								<span class="min-w-0">
									<span class="block truncate">{rejection.title}</span>
									{#if rejection.detail}
										<span class="block truncate text-xs text-muted-foreground">
											{rejection.detail}
										</span>
									{/if}
								</span>
								<Button
									type="button"
									variant="outline"
									size="sm"
									class="shrink-0 pointer-coarse:min-h-11"
									aria-label="Offer {rejection.title} again"
									onclick={() => void offerAgain(rejection)}
								>
									Offer again
								</Button>
							</li>
						{/each}
					</ul>
				</details>
			{/if}
		</ResponsiveDialog.Body>
		<ResponsiveDialog.Footer class="justify-between gap-4">
			<p class="min-w-0 text-xs text-muted-foreground">{source.attribution ?? ''}</p>
			<Button type="button" variant="outline" onclick={() => onOpenChange(false)}>Cancel</Button>
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
