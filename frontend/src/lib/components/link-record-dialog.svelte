<script lang="ts">
	import { untrack } from 'svelte';
	import { toast } from 'svelte-sonner';
	import {
		linkItemToRecord,
		searchItemCandidates,
		type CandidateResponse,
		type ItemSourceLinkResponse,
		type ItemSourceResponse
	} from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import SourceRecordCard from '$lib/components/source-record-card.svelte';
	import { searchLabel, searchStart } from '$lib/item-sources';

	// Find the record at a source that an item is, and remember the match. The search starts from
	// the item's name; picking a result links it. Nothing on the item changes.
	let {
		open,
		itemId,
		itemName,
		source,
		mode = 'link',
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
		onLinked?: (provider: string, link: ItemSourceLinkResponse) => void;
		onChosen?: (candidate: CandidateResponse) => void;
	} = $props();

	let text = $state('');
	let results = $state<CandidateResponse[] | null>(null);
	let searching = $state(false);
	let linking = $state<string | null>(null);
	const choiceWord = $derived(mode === 'choose' ? 'Choose' : 'Link');
	let failure = $state<string | null>(null);

	// Only the latest search may land, so a slow answer cannot replace a newer one.
	let requestId = 0;

	// Each opening starts from the item's name and searches at once.
	// What the search reads is not tracked, so typing does not start another one.
	$effect(() => {
		if (!open) return;
		untrack(() => {
			text = searchStart(itemName);
			results = null;
			failure = null;
			if (text) void search();
		});
	});

	async function search() {
		const query = text.trim();
		if (!query) return;
		const mine = ++requestId;
		searching = true;
		failure = null;
		const result = await searchItemCandidates({
			path: { node_id: itemId },
			body: { provider: source.provider, text: query }
		});
		if (mine !== requestId) return;
		searching = false;
		if (result.error || !result.data) {
			results = null;
			failure = networkAwareError(result).description ?? "Couldn't search just now.";
			return;
		}
		results = result.data;
	}

	async function choose(candidate: CandidateResponse) {
		if (mode === 'choose') {
			onOpenChange(false);
			onChosen?.(candidate);
			return;
		}
		linking = candidate.external_id;
		const result = await linkItemToRecord({
			path: { node_id: itemId, provider: source.provider },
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

	function handleSubmit(event: SubmitEvent) {
		event.preventDefault();
		void search();
	}
</script>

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
					aria-describedby={source.search_hint ? 'link-record-hint' : undefined}
				/>
			</div>
			<Button type="submit" disabled={searching || text.trim() === ''}>
				{searching ? 'Searching…' : 'Search'}
			</Button>
		</form>

		{#if source.search_hint}
			<p id="link-record-hint" class="mt-1.5 text-xs text-muted-foreground">
				{source.search_hint}
			</p>
		{/if}

		<ResponsiveDialog.Body aria-live="polite">
			{#if failure}
				<p class="text-sm text-destructive">{failure}</p>
			{:else if searching}
				<p class="text-sm text-muted-foreground">Looking…</p>
			{:else if results !== null && results.length === 0}
				<p class="text-sm text-muted-foreground">
					Nothing found. Try a different spelling or fewer words.
				</p>
			{:else if results !== null}
				<ul class="divide-y overflow-hidden rounded-xl border">
					{#each results as candidate (candidate.external_id)}
						<li>
							<SourceRecordCard
								{candidate}
								withPictures={results.some((found) => found.image_url !== null)}
								source={source.provider_label}
							>
								{#snippet action({ describedby })}
									{@const label = linking === candidate.external_id ? 'Linking…' : choiceWord}
									<button
										type="button"
										class="shrink-0 rounded-md border px-3 py-1.5 text-sm font-medium after:absolute after:inset-0 focus-visible:outline-2 disabled:opacity-60 pointer-coarse:min-h-11"
										aria-label="{choiceWord} {candidate.title}"
										aria-describedby={describedby}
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
			{/if}
		</ResponsiveDialog.Body>
		<ResponsiveDialog.Footer class="justify-between gap-4">
			<p class="min-w-0 text-xs text-muted-foreground">{source.attribution ?? ''}</p>
			<Button type="button" variant="outline" onclick={() => onOpenChange(false)}>Cancel</Button>
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
