<script lang="ts">
	import RecentRuns from '$lib/components/recent-runs.svelte';
	import { sourcesWaiting } from '$lib/sources-waiting.svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { ArrowRight, Search } from '@lucide/svelte';
	import { untrack } from 'svelte';
	import {
		lookUpRecords,
		searchSourceRecords,
		type LookupGroupResponse,
		type LookupRecordResponse,
		type NodeTypeResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { inSentence } from '$lib/item-sources';
	import { addFromRecord } from '$lib/add-from-record';
	import { auth } from '$lib/auth.svelte.js';
	import { delayedLoading } from '$lib/delayed-loading.svelte.js';
	import { enrichmentSources } from '$lib/enrichment-sources.svelte';
	import {
		groupHeading,
		groupNote,
		lookOnly,
		orderedGroups,
		recordAction,
		recordKey,
		requestBody
	} from '$lib/lookup-view';
	import { loadItemTypes } from '$lib/palette-sources';
	import { editionOf } from '$lib/source-record-view';
	import {
		AUTO_SEARCH_DELAY_MS,
		appendRecords,
		chosenKind,
		chosenKinds,
		kindPresets,
		kindsSummary,
		everyKind,
		kindGroups,
		searchesAsTyped,
		seeAllLabel,
		sourcesQuery
	} from '$lib/sources-view';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import KindPicker from '$lib/components/kind-picker.svelte';
	import ListFoot from '$lib/components/list-foot.svelte';
	import ListRowSkeleton from '$lib/components/list-row-skeleton.svelte';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import Page from '$lib/components/page.svelte';
	import RecordAction from '$lib/components/record-action.svelte';
	import SourceCredits from '$lib/components/source-credits.svelte';
	import SourceRecordCard from '$lib/components/source-record-card.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { SearchField } from '$lib/components/ui/search-field/index.js';

	// Searching outward at the sources (#990): every kind of every turned-on source, the best few
	// of each, with "See all" for a kind that has more. A kind on its own is one list that loads
	// more as it is scrolled (§19). Each record can be opened where it is already an item, or added.

	const PAGE_SIZE = 20;

	const q = $derived((page.url.searchParams.get('q') ?? '').trim());
	const providers = $derived(enrichmentSources.providers);
	const kinds = $derived(chosenKinds(page.url.searchParams.getAll('kind'), providers));
	// One kind is a list of its own; none or several are one group for each kind.
	const chosen = $derived(kinds.length === 1 ? chosenKind(kinds[0].key, providers) : null);
	const presets = $derived(kindPresets(providers));
	const groupsOfKinds = $derived(kindGroups(providers));

	// The field follows the address, so Back shows the words that were searched; typing changes
	// only the field until the search is sent.
	let draft = $derived(q);
	let field = $state<HTMLInputElement | null>(null);
	let types = $state<NodeTypeResponse[]>([]);
	let ready = $state(false);
	// The record being added, by `recordKey`; one at a time.
	let adding = $state<string | null>(null);

	// Every kind at once: one group per kind.
	let groups = $state<LookupGroupResponse[]>([]);
	// One kind: its records so far, and where the next page starts.
	let records = $state<LookupRecordResponse[]>([]);
	let typeIds = $state<string[]>([]);
	let cursor = $state<string | null>(null);
	let hasMore = $state(false);
	let moreFailed = $state(false);

	let loading = $state(false);
	let failure = $state<string | null>(null);
	let seq = 0;
	const skeleton = delayedLoading();
	$effect(() => skeleton.set(loading));

	// Read again on opening the page and on coming back to it, so a source an administrator has
	// since turned on is searched without a reload.
	$effect(() => {
		void enrichmentSources.load(true).then(() => (ready = true));
		void loadItemTypes()
			.then((loaded) => (types = loaded))
			.catch(() => {});
		const back = () => {
			if (document.visibilityState === 'visible') void enrichmentSources.load(true);
		};
		document.addEventListener('visibilitychange', back);
		return () => document.removeEventListener('visibilitychange', back);
	});

	// A new search, or another kind, starts again from the first records.
	$effect(() => {
		const words = q;
		const kind = chosen;
		const several = kinds.map((k) => k.key);
		const sources = providers;
		untrack(() => void search(words, kind, sources, several));
	});

	async function search(
		words: string,
		kind: typeof chosen,
		sources: typeof providers,
		several: string[]
	): Promise<void> {
		const mine = ++seq;
		groups = [];
		records = [];
		cursor = null;
		hasMore = false;
		moreFailed = false;
		failure = null;
		if (!words || sources.length === 0) {
			loading = false;
			return;
		}
		loading = true;
		if (kind) {
			const result = await searchSourceRecords({
				path: { provider: kind.provider, kind: kind.kind },
				body: { text: words, limit: PAGE_SIZE }
			});
			if (mine !== seq) return;
			loading = false;
			if (result.error || !result.data) {
				failure = result.response ? errorMessage(result.error) : networkAwareError(result).title;
				return;
			}
			records = result.data.items;
			typeIds = result.data.type_ids;
			cursor = result.data.next_cursor ?? null;
			hasMore = cursor !== null;
			return;
		}
		const result = await lookUpRecords({
			body: requestBody(words, several.length > 1 ? new Set(several) : everyKind(sources))
		});
		if (mine !== seq) return;
		loading = false;
		if (result.error || !result.data) {
			failure = result.response ? errorMessage(result.error) : networkAwareError(result).title;
			return;
		}
		groups = orderedGroups(result.data);
	}

	async function loadMore() {
		if (!chosen || !cursor || loading) return;
		const mine = seq;
		loading = true;
		moreFailed = false;
		const result = await searchSourceRecords({
			path: { provider: chosen.provider, kind: chosen.kind },
			body: { text: q, cursor, limit: PAGE_SIZE }
		});
		if (mine !== seq) return;
		loading = false;
		if (result.error || !result.data) {
			moreFailed = true;
			return;
		}
		records = appendRecords(records, result.data.items);
		cursor = result.data.next_cursor ?? null;
		hasMore = cursor !== null;
	}

	// A search the person asked for (Search, a kind, See all) is a step Back returns to; one made
	// while typing replaces the address, so Back does not step through every pause.
	function go(words: string, picked: string[], { typed = false } = {}) {
		const path = resolve('/sources');
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- `path` is resolved; only the query is added
		void goto(`${path}${sourcesQuery(words, picked)}`, {
			keepFocus: true,
			noScroll: typed,
			replaceState: typed
		});
	}

	// What is typed is searched once the person pauses, so the sources are asked once for the
	// words, not for every key. Typing again starts the wait again.
	let waiting = $state(false);
	$effect(() => {
		const words = draft;
		if (!searchesAsTyped(words, q)) {
			waiting = false;
			return;
		}
		waiting = true;
		const timer = setTimeout(() => {
			waiting = false;
			untrack(() =>
				go(
					words.trim(),
					kinds.map((k) => k.key),
					{ typed: true }
				)
			);
		}, AUTO_SEARCH_DELAY_MS);
		return () => clearTimeout(timer);
	});
	const searching = $derived(waiting || (loading && records.length === 0 && groups.length === 0));

	function submit(event: SubmitEvent) {
		event.preventDefault();
		waiting = false;
		go(
			draft.trim(),
			kinds.map((k) => k.key)
		);
	}

	// A result's title opens the record's own page: what its source links to it, and which are yours.
	const recordHref = (provider: string, kind: string, id: string) =>
		resolve('/sources/[provider]/[kind]/[id]', { provider, kind, id });

	// The item holding another edition of a record, when you have the book but not this one.
	function editionHref(record: LookupRecordResponse): string | undefined {
		const item = editionOf(record);
		return item ? resolve('/items/[id]', { id: item }) : undefined;
	}

	function open(itemId: string) {
		void goto(resolve('/items/[id]', { id: itemId }));
	}

	async function add(provider: string, record: LookupRecordResponse, type: NodeTypeResponse) {
		adding = recordKey(provider, record.external_id);
		const path = await addFromRecord(record, provider, type);
		adding = null;
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- `path` is resolved; only the query is added
		if (path) void goto(path);
	}
</script>

<svelte:head>
	<title>{q ? `“${q}” at your sources` : 'Sources'} - Menagerist</title>
</svelte:head>

<Page width="reading" class="gap-5">
	<div>
		<h1 class="font-heading text-3xl font-semibold tracking-tight">Sources</h1>
		<p class="mt-1 text-muted-foreground">
			Look for films, books, people and more at your sources, and add what you're missing.
		</p>
	</div>

	{#if ready && providers.length === 0}
		<div class="rounded-xl border bg-card p-5">
			<p class="font-medium">No sources are turned on</p>
			<p class="mt-1 text-sm text-muted-foreground">
				Sources such as TMDB and Open Library fill in details and find what you're missing.
				{#if auth.can('settings:instance:read')}
					Turn one on in the server settings.
				{:else}
					Ask whoever runs this Menagerist to turn one on.
				{/if}
			</p>
			{#if auth.can('settings:instance:read')}
				<Button
					href={`${resolve('/settings/server')}?section=enrichment-sources`}
					variant="outline"
					class="mt-3"
				>
					Open the source settings
				</Button>
			{/if}
		</div>
	{:else}
		<form role="search" class="flex gap-2" onsubmit={submit}>
			<label for="sources-q" class="sr-only">Search your sources</label>
			<SearchField
				id="sources-q"
				bind:value={draft}
				bind:ref={field}
				placeholder="A title, a name, or an ISBN"
				class="min-w-0 flex-1"
			/>
			<Button type="submit" disabled={!draft.trim()} class="pointer-coarse:min-h-11">
				<Search class="size-4" aria-hidden="true" />
				Search
			</Button>
		</form>
		<p role="status" class="-mt-3 flex min-h-5 items-center gap-2 text-sm text-muted-foreground">
			{#if searching && draft.trim()}
				<!-- Not beside the list's skeleton: one loading sign at a time (§13a). -->
				{#if waiting || !skeleton.show}<Spinner class="size-3.5" />{/if}
				Searching your sources…
			{/if}
		</p>

		{#if providers.length > 0}
			<div class="flex items-center gap-2">
				<span class="text-sm text-muted-foreground">Look in</span>
				<KindPicker
					groups={groupsOfKinds}
					{presets}
					selected={kinds.map((k) => k.key)}
					summary={kindsSummary(kinds, presets, providers.length > 1)}
					onapply={(keys) => go(q, keys)}
				/>
			</div>
		{/if}

		{#if !q}
			<p class="text-sm text-muted-foreground">
				Search to see what your sources have. Anything already in your collection says so, with a
				way to open it.
			</p>
		{:else if failure}
			<LoadFailed
				what="the results from your sources"
				onretry={() =>
					void search(
						q,
						chosen,
						providers,
						kinds.map((k) => k.key)
					)}
			/>
		{:else if loading && records.length === 0 && groups.length === 0}
			{#if skeleton.show}<ListRowSkeleton count={5} tile />{/if}
		{:else if chosen}
			<section aria-label={`${chosen.label} · ${chosen.source}`}>
				{#if records.length === 0}
					<p class="text-sm text-muted-foreground">
						{chosen.source} has no {inSentence(chosen.label)} for “{q}”.
					</p>
				{:else}
					<ul class="divide-y rounded-xl border bg-card">
						{#each records as record (record.external_id)}
							<li>
								<SourceRecordCard
									candidate={record}
									source={chosen.source}
									href={recordHref(chosen.provider, chosen.kind, record.external_id)}
									editionHref={editionHref(record)}
									withPictures
								>
									{#snippet action({ describedby, stretch })}
										<RecordAction
											action={recordAction({ type_ids: typeIds }, record)}
											title={record.title}
											{types}
											{describedby}
											{stretch}
											busy={adding !== null}
											working={adding === recordKey(chosen.provider, record.external_id)}
											onopen={open}
											onadd={(type) => void add(chosen.provider, record, type)}
										/>
									{/snippet}
								</SourceRecordCard>
							</li>
						{/each}
					</ul>
					<ListFoot
						{loading}
						{hasMore}
						rows={records.length}
						noun="record"
						failed={moreFailed}
						onload={() => void loadMore()}
						onretry={() => void loadMore()}
					/>
				{/if}
			</section>
		{:else}
			<div class="flex flex-col gap-6">
				{#each groups as group (`${group.provider}:${group.kind}`)}
					{const note = $derived(groupNote(group))}
					<section aria-label={groupHeading(group)} class="flex flex-col gap-2">
						<h2 class="text-sm font-medium text-muted-foreground">{groupHeading(group)}</h2>
						{#if note}
							<p class="text-sm text-muted-foreground">{note}</p>
						{:else}
							<ul class="divide-y rounded-xl border bg-card">
								{#each group.records as record (record.external_id)}
									<li>
										<SourceRecordCard
											candidate={record}
											source={group.provider_label}
											href={recordHref(group.provider, group.kind, record.external_id)}
											editionHref={editionHref(record)}
											withPictures
										>
											{#snippet action({ describedby, stretch })}
												<RecordAction
													action={recordAction(group, record)}
													title={record.title}
													{types}
													{describedby}
													{stretch}
													busy={adding !== null}
													working={adding === recordKey(group.provider, record.external_id)}
													onopen={open}
													onadd={(type) => void add(group.provider, record, type)}
												/>
											{/snippet}
										</SourceRecordCard>
									</li>
								{/each}
							</ul>
							{#if lookOnly(group)}
								<p class="text-xs text-muted-foreground">
									None of your item types takes these yet. Open one at its source.
								</p>
							{/if}
							{#if group.has_more}
								<Button
									variant="ghost"
									size="sm"
									class="self-start pointer-coarse:min-h-11"
									onclick={() => go(q, [`${group.provider}:${group.kind}`])}
								>
									{seeAllLabel(group)}
								</Button>
							{/if}
						{/if}
					</section>
				{/each}
			</div>
		{/if}

		<SourceCredits {providers} class="border-t pt-3" />
	{/if}
	{#if providers.length > 0 && !q}
		<a
			href={resolve('/sources/findings')}
			class="flex items-center gap-3 rounded-xl border bg-card px-3 py-3 hover:bg-accent focus-visible:bg-accent"
		>
			<span class="min-w-0 flex-1 text-sm font-medium">
				{#if sourcesWaiting.count > 0}
					{sourcesWaiting.count}
					{sourcesWaiting.count === 1 ? 'item is' : 'items are'} waiting for you
				{:else}
					Gaps and connections in your collection
				{/if}
			</span>
			<ArrowRight class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
		</a>
		<RecentRuns />
	{/if}
</Page>
