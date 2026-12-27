<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { ExternalLink } from '@lucide/svelte';
	import { untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import {
		listEdges,
		lookUpSourceRecord,
		type EdgeResponse,
		type LookupGroupResponse,
		type LookupRecordResponse,
		type NodeTypeResponse,
		type SourceRecordResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { addFromRecord } from '$lib/add-from-record';
	import { delayedLoading } from '$lib/delayed-loading.svelte.js';
	import { enrichmentSources } from '$lib/enrichment-sources.svelte';
	import { inSentence } from '$lib/item-sources';
	import { lookOnly, recordAction, recordKey } from '$lib/lookup-view';
	import { loadItemTypes } from '$lib/palette-sources';
	import { readPages } from '$lib/paging';
	import { connectedTo, soleItem } from '$lib/record-connect';
	import { recordLines } from '$lib/record-lines';
	import {
		chosenFilter,
		editionOf,
		filterCounts,
		haveLine,
		recordQuery,
		shownGroups,
		cutNote,
		showAllLabel,
		visibleRecords,
		type RecordFilter
	} from '$lib/source-record-view';
	import ConnectRecord from '$lib/components/connect-record.svelte';
	import LinkYours from '$lib/components/link-yours.svelte';
	import ListRowSkeleton from '$lib/components/list-row-skeleton.svelte';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import Page from '$lib/components/page.svelte';
	import RecordAction from '$lib/components/record-action.svelte';
	import RecordElsewhere from '$lib/components/record-elsewhere.svelte';
	import SourceCredits from '$lib/components/source-credits.svelte';
	import SourceRecordCard from '$lib/components/source-record-card.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import BackButton from '$lib/components/back-button.svelte';

	// One record at one source (#1009): the record, what the source states is linked to it, and
	// which of those the person has. A missing one can be added as an item type whose saved source
	// takes its kind; every linked record opens its own page, so the person can keep exploring.

	const FILTERS: { key: RecordFilter; label: string }[] = [
		{ key: 'all', label: 'All' },
		{ key: 'missing', label: 'Missing' },
		{ key: 'yours', label: 'Yours' }
	];

	const provider = $derived(page.params.provider ?? '');
	const kind = $derived(page.params.kind ?? '');
	const id = $derived(page.params.id ?? '');
	const filter = $derived(chosenFilter(page.url.searchParams.get('show')));

	let view = $state<SourceRecordResponse | null>(null);
	// The groups opened to show every record, not only the first few.
	const openedGroups = new SvelteSet<string>();
	let loading = $state(true);
	let failure = $state<string | null>(null);
	let notFound = $state(false);
	let types = $state<NodeTypeResponse[]>([]);
	// The record being added, by `recordKey`; one at a time.
	let adding = $state<string | null>(null);
	// What the other sources answered, once asked.
	let elsewhere = $state<LookupGroupResponse[] | null>(null);
	const otherSources = $derived(
		enrichmentSources.providers.some((source) => source.key !== view?.provider)
	);
	// A source can name a picture it does not have (an author with no photo): it is left out.
	let broken = $state<string[]>([]);
	const pictures = $derived(
		(view?.pictures ?? []).filter((picture) => !broken.includes(picture.image_url))
	);
	// The item this record is, if it is exactly one, and the items it is already connected to: a
	// linked record that is yours too, and not yet connected, can be connected from here (#368).
	const ownItem = $derived(soleItem(view?.record.item_ids ?? []));
	// Null until read, so nothing is offered that turns out to be connected already.
	let connected = $state<ReadonlySet<string> | null>(null);
	let seq = 0;
	const skeleton = delayedLoading();
	$effect(() => skeleton.set(loading));

	const counts = $derived(filterCounts(view?.groups ?? []));
	const groups = $derived(shownGroups(view?.groups ?? [], filter));
	const lines = $derived(recordLines(view?.record.details ?? []));
	// The credit of every source the page shows something from.
	const credited = $derived(
		enrichmentSources.providers.filter(
			(source) =>
				source.key === view?.provider ||
				view?.pictures.some((picture) => picture.provider === source.key) ||
				elsewhere?.some((group) => group.provider === source.key && group.records.length > 0)
		)
	);

	$effect(() => {
		void enrichmentSources.load();
		void loadItemTypes()
			.then((loaded) => (types = loaded))
			.catch(() => {});
	});

	$effect(() => {
		const address = { provider, kind, id };
		untrack(() => void load(address));
	});

	$effect(() => {
		const own = ownItem;
		connected = null;
		if (!own) return;
		void readPages<EdgeResponse>((after) =>
			listEdges({ query: { node_id: own, after, limit: 100 } })
		).then(({ rows, ok }) => {
			// A failed read offers nothing, rather than offering what may be connected already.
			if (own === ownItem && ok) connected = connectedTo(rows, own);
		});
	});

	/** The item of a related record that could be connected to this record's item, if any. */
	function connectable(record: LookupRecordResponse): string | null {
		const other = soleItem(record.item_ids);
		return connected && other && ownItem && other !== ownItem && !connected.has(other)
			? other
			: null;
	}

	async function load(address: { provider: string; kind: string; id: string }) {
		const mine = ++seq;
		loading = true;
		failure = null;
		notFound = false;
		view = null;
		openedGroups.clear();
		elsewhere = null;
		const result = await lookUpSourceRecord({
			path: { provider: address.provider, kind: address.kind, external_id: address.id }
		});
		if (mine !== seq) return;
		loading = false;
		if (result.response?.status === 404) {
			notFound = true;
			return;
		}
		if (result.error || !result.data) {
			failure = result.response ? errorMessage(result.error) : networkAwareError(result).title;
			return;
		}
		view = result.data;
	}

	const recordHref = (source: string, of: string, record: string) =>
		resolve('/sources/[provider]/[kind]/[id]', { provider: source, kind: of, id: record });

	function show(next: RecordFilter) {
		const path = recordHref(provider, kind, id);
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- `path` is resolved; only the query is added
		void goto(`${path}${recordQuery(next)}`, {
			keepFocus: true,
			noScroll: true,
			replaceState: true
		});
	}

	// The item holding another edition of a record, when you have the book but not this one.
	function editionHref(record: LookupRecordResponse): string | undefined {
		const item = editionOf(record);
		return item ? resolve('/items/[id]', { id: item }) : undefined;
	}

	function open(itemId: string) {
		void goto(resolve('/items/[id]', { id: itemId }));
	}

	async function add(record: LookupRecordResponse, source: string, type: NodeTypeResponse) {
		adding = recordKey(source, record.external_id);
		const path = await addFromRecord(record, source, type);
		adding = null;
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- `path` is resolved; only the query is added
		if (path) void goto(path);
	}
</script>

<svelte:head>
	<title>{view ? `${view.record.title} at ${view.provider_label}` : 'Sources'} - Menagerist</title>
</svelte:head>

<Page width="reading" class="gap-5">
	<BackButton fallback={resolve('/sources')} />

	{#if loading}
		{#if skeleton.show}
			<div aria-hidden="true"><ListRowSkeleton count={4} /></div>
		{/if}
	{:else if notFound}
		<div class="rounded-xl border bg-card p-5">
			<p class="font-medium">This record isn't there</p>
			<p class="mt-1 text-sm text-muted-foreground">
				The source doesn't have it, or it isn't turned on any more.
			</p>
		</div>
	{:else if failure || !view}
		<LoadFailed what="this record" onretry={() => void load({ provider, kind, id })} />
	{:else}
		<header class="flex flex-col gap-4">
			{#if pictures.length > 0}
				<!-- Every source's picture of it side by side; a phone scrolls them sideways -->
				<ul
					class="flex snap-x snap-mandatory gap-3 overflow-x-auto pb-1"
					aria-label="Pictures from your sources"
				>
					{#each pictures as picture (`${picture.provider}:${picture.external_id}`)}
						<li class="shrink-0 snap-start">
							<figure class="flex flex-col gap-1">
								<img
									src={picture.image_url}
									alt="{view.record.title} at {picture.provider_label}"
									onerror={() => (broken = [...broken, picture.image_url])}
									class="h-56 w-auto max-w-[70vw] rounded-lg bg-muted object-cover sm:h-64"
								/>
								<figcaption class="text-xs text-muted-foreground">
									{#if picture.url}
										<!-- eslint-disable svelte/no-navigation-without-resolve -- the source's own site -->
										<a
											href={picture.url}
											target="_blank"
											rel="noopener noreferrer"
											class="inline-flex items-center gap-1 underline-offset-4 hover:text-foreground hover:underline pointer-coarse:min-h-11"
										>
											{picture.provider_label}
											<ExternalLink class="size-3" aria-hidden="true" />
										</a>
										<!-- eslint-enable svelte/no-navigation-without-resolve -->
									{:else}
										{picture.provider_label}
									{/if}
								</figcaption>
							</figure>
						</li>
					{/each}
				</ul>
			{/if}
			<div>
				<p class="text-sm text-muted-foreground">{view.kind_label} · {view.provider_label}</p>
				<h1 class="font-heading text-3xl font-semibold tracking-tight text-balance">
					{view.record.title}
				</h1>
				{#each lines as line, index (index)}
					<p class={index === 0 ? 'mt-1 text-foreground/80' : 'text-sm text-muted-foreground'}>
						{line}
					</p>
				{/each}
			</div>
			{#if view.summary}
				<p class="whitespace-pre-line text-muted-foreground">{view.summary}</p>
			{/if}
			<div class="flex flex-wrap items-center gap-2">
				<span class="relative">
					<RecordAction
						action={recordAction(view, view.record)}
						title={view.record.title}
						{types}
						describedby=""
						busy={adding !== null}
						working={adding === recordKey(view.provider, view.record.external_id)}
						onopen={open}
						onadd={(type) => view && void add(view.record, view.provider, type)}
					/>
				</span>
				<LinkYours
					itemIds={view.record.item_ids}
					provider={view.provider}
					providerLabel={view.provider_label}
					kind={view.kind}
					externalId={view.record.external_id}
					title={view.record.title}
				/>
				{#if editionHref(view.record)}
					<Button
						href={editionHref(view.record)}
						variant="ghost"
						size="sm"
						class="pointer-coarse:min-h-11"
					>
						You have another edition
					</Button>
				{/if}
				{#if view.record.url}
					<Button
						href={view.record.url}
						target="_blank"
						rel="noopener noreferrer"
						variant="ghost"
						size="sm"
						class="pointer-coarse:min-h-11"
					>
						Open at {view.provider_label}
						<ExternalLink class="size-4" aria-hidden="true" />
					</Button>
				{/if}
			</div>
		</header>

		{#if otherSources}
			{#key `${provider}/${kind}/${id}`}
				<RecordElsewhere
					{provider}
					{kind}
					{id}
					{types}
					{adding}
					bind:groups={elsewhere}
					onopen={open}
					onadd={(record, source, type) => void add(record, source, type)}
				/>
			{/key}
		{/if}

		{#if view.groups.length === 0}
			<p class="text-sm text-muted-foreground">
				{view.provider_label} doesn't link anything to this.
			</p>
		{:else}
			<nav aria-label="Show">
				<ul class="flex gap-1.5 overflow-x-auto pb-1">
					{#each FILTERS as choice (choice.key)}
						<li class="shrink-0">
							<Button
								variant={filter === choice.key ? 'secondary' : 'outline'}
								size="sm"
								aria-current={filter === choice.key ? 'page' : undefined}
								class="rounded-full pointer-coarse:min-h-11"
								onclick={() => show(choice.key)}
							>
								{choice.label}
								<span class="text-muted-foreground tabular-nums">{counts[choice.key]}</span>
							</Button>
						</li>
					{/each}
				</ul>
			</nav>

			{#if groups.length === 0}
				<p class="text-sm text-muted-foreground">
					{filter === 'missing'
						? "You're not missing any of these."
						: 'None of these are yours yet.'}
				</p>
			{/if}
			<div class="flex flex-col gap-6">
				{#each groups as group (group.key)}
					<section aria-label={group.label} class="flex flex-col gap-2">
						<div class="flex flex-wrap items-baseline justify-between gap-x-3">
							<h2 class="font-medium">{group.label}</h2>
							<p class="text-sm text-muted-foreground">
								{haveLine(view.groups.find((g) => g.key === group.key) ?? group)}
							</p>
						</div>
						<!-- A row that scrolls sideways on a phone, a grid from `sm` up -->
						<ul
							class="flex snap-x snap-mandatory gap-2 overflow-x-auto pb-1 sm:grid sm:grid-cols-2 sm:overflow-visible"
						>
							{#each visibleRecords(group.records, openedGroups.has(group.key)) as record (record.external_id)}
								<li
									class="w-[85%] shrink-0 snap-start overflow-hidden rounded-xl border bg-card sm:w-auto"
								>
									<SourceRecordCard
										candidate={record}
										source={view.provider_label}
										href={recordHref(view.provider, group.kind, record.external_id)}
										editionHref={editionHref(record)}
										withPictures
									>
										{#snippet action({ describedby, stretch })}
											{const other = $derived(connectable(record))}
											<span class="flex flex-wrap items-center justify-end gap-1">
												<RecordAction
													action={recordAction(group, record)}
													title={record.title}
													{types}
													{describedby}
													{stretch}
													busy={adding !== null}
													working={view !== null &&
														adding === recordKey(view.provider, record.external_id)}
													onopen={open}
													onadd={(type) => view && void add(record, view.provider, type)}
												/>
												{#if other && ownItem && view}
													<span class="relative z-10">
														<ConnectRecord
															ownId={ownItem}
															otherId={other}
															ownTitle={view.record.title}
															title={record.title}
															onconnected={(id) =>
																(connected = new Set([...(connected ?? []), id]))}
														/>
													</span>
												{/if}
											</span>
										{/snippet}
									</SourceRecordCard>
								</li>
							{/each}
						</ul>
						{#if showAllLabel(group.records.length, openedGroups.has(group.key))}
							<Button
								variant="outline"
								size="sm"
								class="self-start pointer-coarse:min-h-11"
								onclick={() => openedGroups.add(group.key)}
							>
								{showAllLabel(group.records.length, openedGroups.has(group.key))}
							</Button>
						{/if}
						{#if cutNote(group.records.length, group.total)}
							<p class="text-xs text-muted-foreground">
								{cutNote(group.records.length, group.total)}
							</p>
						{/if}
						{#if lookOnly(group)}
							<p class="text-xs text-muted-foreground">
								None of your item types takes {inSentence(group.kind_label)} from {view.provider_label}
								yet. Choose it in a type's sources to add these.
							</p>
						{/if}
					</section>
				{/each}
			</div>
		{/if}

		<SourceCredits providers={credited} class="border-t pt-3" />
	{/if}
</Page>
