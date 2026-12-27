<script lang="ts">
	import { untrack } from 'svelte';
	import { MediaQuery } from 'svelte/reactivity';
	import { resolve } from '$app/paths';
	import { ArrowDownUp, SlidersHorizontal } from '@lucide/svelte';
	import {
		listTimeline,
		listTimelineLanes,
		listUndated,
		summariseTimeline,
		summariseTimelineLanes,
		type TimelineBandResponse,
		type TimelineLaneCountResponse,
		type EdgeTypeResponse,
		type MapItemResponse,
		type NodeTypeResponse,
		type TimelineEventResponse,
		type TimelineSummaryResponse
	} from '$lib/api/client';
	import { errorMessage } from '$lib/api/errors';
	import ListFoot from '$lib/components/list-foot.svelte';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import { fetchAllEdgeTypes } from '$lib/edge-types';
	import { PagedList } from '$lib/paged-list.svelte';
	import type { Query } from '$lib/query/types';
	import DetailsMenu from './details-menu.svelte';
	import { connectionParams } from './details';
	import LaneOptions from './lane-options.svelte';
	import { columnKey, columnsOf, keepFor, laneBy, laneName, laneOptions, newLanes } from './lanes';
	import TimelineBands from './timeline-bands.svelte';
	import TimelineChart from './timeline-chart.svelte';
	import TimelineEvents from './timeline-events.svelte';
	import TimelineLanes from './timeline-lanes.svelte';
	import {
		barsFor,
		choiceParams,
		countLine,
		countWithin,
		fieldChoices,
		pathTo,
		periodName,
		readField,
		readDetails,
		readPeriod,
		spanOf,
		undatedLine,
		type TimelineChoices
	} from './words';

	// The dates of the items a search finds, and of their connections, on whichever page asks. The
	// chart says where they are and goes to them; the list has every one.
	let {
		query,
		itemTypes,
		choices,
		onchoose,
		narrowed,
		nothing = 'None of your items or connections has a date yet.',
		revision = 0
	}: {
		/** What the items must match. */
		query: Query;
		itemTypes: readonly NodeTypeResponse[];
		choices: TimelineChoices;
		onchoose: (choices: TimelineChoices) => void;
		/** Whether the person has narrowed what is shown, for the words when nothing has a date. */
		narrowed: boolean;
		/** What to say when nothing has a date and nothing was narrowed. */
		nothing?: string;
		/** Changes when the items may have, to read them again. */
		revision?: number;
	} = $props();

	const within = $derived(readPeriod(choices.within));
	const field = $derived(readField(choices.field));
	const order = $derived(choices.oldestFirst ? ('asc' as const) : ('desc' as const));
	// As a string, so that the same kinds read again are not taken for others.
	const details = $derived(choiceParams(choices).details);

	// The items, as one string so that they are read again only when that changes.
	const base = $derived(JSON.stringify({ query: { v: query.v, where: query.where }, field }));

	let summary = $state.raw<TimelineSummaryResponse | null>(null);
	let problem = $state<string | null>(null);
	let attempt = $state(0);
	// By its value, as what it is read from may be replaced with the same in it.
	const changes = $derived(revision);

	let relationships = $state.raw<EdgeTypeResponse[] | null>(null);
	let relationshipsFailed = $state(false);
	$effect(() => {
		void attempt;
		if (untrack(() => relationships)) return;
		let stale = false;
		relationshipsFailed = false;
		void fetchAllEdgeTypes().then((types) => {
			if (stale) return;
			relationships = types;
			relationshipsFailed = types === null;
		});
		return () => {
			stale = true;
		};
	});

	// What splits the dates into lanes, and the lanes there are, the busiest first.
	const lanesBy = $derived(choices.lanes ? laneBy(choices.lanes.by) : null);
	const laneOf = $derived(lanesBy ? JSON.stringify(lanesBy) : '');
	let laneCounts = $state.raw<{
		for: string;
		lanes: TimelineLaneCountResponse[];
		more: number;
	} | null>(null);
	let lanesFailed = $state<string | null>(null);
	$effect(() => {
		void changes;
		void attempt;
		const asked = laneOf;
		void base;
		lanesFailed = null;
		if (!laneOf) return;
		let stale = false;
		void listTimelineLanes({
			body: { ...JSON.parse(base), lanes: JSON.parse(laneOf), limit: 100 }
		})
			.then(({ data, error }) => {
				if (stale) return;
				if (data) laneCounts = { for: asked, lanes: data.lanes, more: data.more };
				else {
					laneCounts = null;
					lanesFailed = errorMessage(error);
				}
			})
			.catch(() => {
				if (stale) return;
				laneCounts = null;
				lanesFailed = "Couldn't read the lanes. Check that you are online.";
			});
		return () => {
			stale = true;
		};
	});
	// The last lanes read stay while others are read for a changed search.
	const lanesNow = $derived(laneOf && laneCounts?.for === laneOf ? laneCounts : null);
	const ways = $derived(relationships ? laneOptions(itemTypes, relationships) : []);
	const nameOf = (lane: { key: string | null; label?: string | null }) =>
		laneName(lane, choices.lanes?.by ?? '', itemTypes, ways);
	const columns = $derived(
		choices.lanes && lanesNow ? columnsOf(lanesNow.lanes, lanesNow.more, choices.lanes, nameOf) : []
	);
	const noneName = $derived(nameOf({ key: null }));
	// A phone shows one lane at a time, as can a wider screen if asked.
	const wide = new MediaQuery('(min-width: 768px)', true);
	const oneAtATime = $derived(!!choices.lanes && (choices.lanes.layout === 'one' || !wide.current));
	const alongTime = $derived(!!choices.lanes && choices.lanes.layout === 'bands' && !oneAtATime);
	// One at a time, or along time with a dot chosen, the dates are of one lane.
	const inView = $derived(
		oneAtATime || alongTime
			? (columns.find((column) => columnKey(column) === choices.lane) ?? null)
			: null
	);
	// The lanes are known before the dates are read, so a lane in view is read once.
	const ready = $derived(!laneOf || lanesNow !== null || lanesFailed !== null);
	// Lanes that could not be made are left off, and the page says so.
	const lanesOn = $derived(lanesFailed ? null : lanesBy);

	// Whose dates, as one string so that they are read again only when that changes.
	const whose = $derived(
		JSON.stringify({
			...JSON.parse(base),
			...(lanesOn ? { lanes: { ...lanesOn, ...(inView ? keepFor(inView, columns) : {}) } } : {})
		})
	);
	let lanesOpen = $state(false);

	// Along time, each band's dates by month, read for the lanes shown together.
	const bandsAsked = $derived(
		alongTime && lanesOn && columns.length
			? JSON.stringify({
					...JSON.parse(base),
					lanes: lanesOn,
					bands: columns.map((column) => keepFor(column, columns)),
					scale: 'month'
				})
			: ''
	);
	// The columns they are counts of, as the counts are matched to them in order.
	const bandKeys = $derived(columns.map(columnKey).join('\n'));
	let bandCounts = $state.raw<{ keys: string; bands: TimelineBandResponse[] } | null>(null);
	let bandsFailed = $state<string | null>(null);
	$effect(() => {
		void changes;
		void attempt;
		const asked = bandsAsked;
		const keys = untrack(() => bandKeys);
		bandsFailed = null;
		if (!asked) return;
		let stale = false;
		void summariseTimelineLanes({ body: JSON.parse(asked) })
			.then(({ data, error }) => {
				if (stale) return;
				if (data) bandCounts = { keys, bands: data.bands };
				else bandsFailed = errorMessage(error);
			})
			.catch(() => {
				if (!stale) bandsFailed = "Couldn't read the lanes. Check that you are online.";
			});
		return () => {
			stale = true;
		};
	});
	// The last bands stay while others are read for a changed search, but not for other lanes.
	const bandsNow = $derived(bandsAsked && bandCounts?.keys === bandKeys ? bandCounts.bands : null);
	// The bands take the place of the period bars, when there are any to show.
	const bandsShown = $derived(alongTime && columns.length > 0);

	$effect(() => {
		void changes;
		void attempt;
		if (!ready) return;
		const body = JSON.parse(whose);
		let stale = false;
		problem = null;
		// By month, from which the years and decades are worked out.
		void summariseTimeline({ body: { ...body, scale: 'month' } })
			.then(({ data, error }) => {
				if (stale) return;
				if (data) summary = data;
				else problem = errorMessage(error);
			})
			.catch(() => {
				if (!stale) problem = "Couldn't read your dates. Check that you are online.";
			});
		return () => {
			stale = true;
		};
	});

	type Asked = {
		whose: string;
		within: string | null;
		order: 'asc' | 'desc';
		details: string;
	};
	const list = new PagedList<TimelineEventResponse, Asked>(async ({ after, params }) => {
		const { data, error, response } = await listTimeline({
			body: {
				...JSON.parse(params.whose),
				...spanOf(params.within),
				...connectionParams({ every: false, kinds: readDetails(params.details) }),
				order: params.order,
				cursor: after,
				limit: 50
			}
		});
		return { data: data?.events, error, response, cursor: data?.next_cursor };
	});
	$effect(() => {
		void changes;
		void attempt;
		if (!ready) return;
		void list.load({ whose, within, order, details }, { keepRows: true });
	});

	// The rows stay while others are read; if those would not load, they are not what was chosen.
	const outdated = $derived(
		list.rowsFor !== null &&
			(list.rowsFor.whose !== whose ||
				list.rowsFor.within !== within ||
				list.rowsFor.order !== order ||
				list.rowsFor.details !== details)
	);
	const listFailed = $derived(list.failed || (list.nextFailed && outdated));

	const months = $derived(summary?.periods ?? []);
	const bars = $derived(barsFor(months, within));
	const count = $derived(countWithin(months, within));
	const fields = $derived(fieldChoices(summary?.fields ?? [], relationships ?? []));
	const fieldName = $derived(
		field ? (fields.find((choice) => choice.value === choices.field)?.label ?? null) : null
	);
	// One chosen in a saved view may have been deleted since.
	const fieldGone = $derived(field !== null && summary !== null && fieldName === null);
	const choose = (changed: Partial<TimelineChoices>) => onchoose({ ...choices, ...changed });

	// The items with no date, read when they are asked for.
	let undatedOpen = $state(false);
	const undated = new PagedList<MapItemResponse, string>(async ({ after, params }) => {
		const { data, error, response } = await listUndated({
			body: { ...JSON.parse(params), cursor: after, limit: 50 }
		});
		return { data: data?.items, error, response, cursor: data?.next_cursor };
	});
	$effect(() => {
		if (undatedOpen) untrack(() => void undated.load(base));
	});

	const alsoUnder = (event: TimelineEventResponse): string | null =>
		choices.lanes && event.lanes.length
			? `Under ${event.lanes.map((lane) => nameOf(lane)).join(', ')}`
			: null;
	const datesIn = (n: number) => `${n.toLocaleString('en-GB')} ${n === 1 ? 'date' : 'dates'}`;
	function chooseLanes(by: string) {
		const lanes = by ? (choices.lanes ? { ...choices.lanes, by, shown: [] } : newLanes(by)) : null;
		choose({ lanes, lane: null });
	}
</script>

{#snippet failure(words: string)}
	<Alert.Root variant="destructive">
		<Alert.Title>{words}</Alert.Title>
		<Alert.Description>
			<Button
				variant="outline"
				size="sm"
				class="mt-2 pointer-coarse:h-11"
				onclick={() => (attempt += 1)}
			>
				Try again
			</Button>
		</Alert.Description>
	</Alert.Root>
{/snippet}

{#if problem || relationshipsFailed}
	{@render failure(problem ?? "Couldn't read your dates.")}
{:else if !summary || !relationships || !ready}
	<p class="flex items-center gap-2 text-muted-foreground" role="status">
		<Spinner class="size-4" aria-hidden="true" /> Finding dates…
	</p>
{:else}
	{#if lanesFailed}
		<Alert.Root>
			<Alert.Title>These lanes can't be shown</Alert.Title>
			<Alert.Description>
				{lanesFailed}
				<div class="mt-2 flex flex-wrap gap-2">
					<Button
						variant="outline"
						size="sm"
						class="pointer-coarse:h-11"
						onclick={() => (attempt += 1)}
					>
						Try again
					</Button>
					<Button
						variant="outline"
						size="sm"
						class="pointer-coarse:h-11"
						onclick={() => chooseLanes('')}
					>
						No lanes
					</Button>
				</div>
			</Alert.Description>
		</Alert.Root>
	{/if}
	{#if summary.warnings.length}
		<Alert.Root>
			<Alert.Title>Part of this filter no longer applies</Alert.Title>
			<Alert.Description>{summary.warnings.map((w) => w.message).join(' ')}</Alert.Description>
		</Alert.Root>
	{/if}
	<div class="flex flex-wrap items-center gap-2">
		<p class="mr-auto text-sm text-muted-foreground" role="status">
			{fieldGone ? '' : countLine(count, within)}
		</p>
		{#if fields.length > 1 && !fieldGone}
			<NativeSelect.Root
				aria-label="Which dates"
				class="pointer-coarse:h-11"
				value={field ? choices.field : ''}
				onchange={(event) => choose({ field: event.currentTarget.value || null })}
			>
				<NativeSelect.Option value="">Every date</NativeSelect.Option>
				{#each fields as choice (choice.value)}
					<NativeSelect.Option value={choice.value}>{choice.label}</NativeSelect.Option>
				{/each}
			</NativeSelect.Root>
		{/if}
		{#if ways.length}
			<NativeSelect.Root
				aria-label="Lanes"
				class="pointer-coarse:h-11"
				value={choices.lanes?.by ?? ''}
				onchange={(event) => chooseLanes(event.currentTarget.value)}
			>
				<NativeSelect.Option value="">No lanes</NativeSelect.Option>
				{#each ['Item', 'Connected item', 'Field', 'Place'] as group (group)}
					{const listed = $derived(ways.filter((way) => way.group === group))}
					{#if listed.length}
						<NativeSelect.OptGroup label={group === 'Item' ? 'Lanes by' : group}>
							{#each listed as way (way.value)}
								<NativeSelect.Option value={way.value}>{way.label}</NativeSelect.Option>
							{/each}
						</NativeSelect.OptGroup>
					{/if}
				{/each}
			</NativeSelect.Root>
		{/if}
		{#if choices.lanes && lanesNow}
			<Button
				variant="outline"
				class="pointer-coarse:h-11"
				aria-haspopup="dialog"
				onclick={() => (lanesOpen = true)}
			>
				<SlidersHorizontal aria-hidden="true" />
				Lane options
			</Button>
		{/if}
		<DetailsMenu
			whose={JSON.parse(base)}
			shown={{ every: false, kinds: choices.details }}
			{relationships}
			onchange={(next) => choose({ details: next.kinds })}
		/>
		<Button
			variant="outline"
			class="pointer-coarse:h-11"
			onclick={() => choose({ oldestFirst: !choices.oldestFirst })}
		>
			<ArrowDownUp aria-hidden="true" />
			{choices.oldestFirst ? 'Oldest first' : 'Newest first'}
		</Button>
	</div>
	{#if within}
		<nav aria-label="Period" class="flex flex-wrap items-center gap-1 text-sm">
			<Button
				variant="ghost"
				size="sm"
				class="pointer-coarse:h-11"
				onclick={() => choose({ within: null })}
			>
				All dates
			</Button>
			{#each pathTo(within) as period (period)}
				<span class="text-muted-foreground" aria-hidden="true">›</span>
				<Button
					variant="ghost"
					size="sm"
					class="pointer-coarse:h-11"
					aria-current={period === within ? 'true' : undefined}
					disabled={period === within}
					onclick={() => choose({ within: period })}
				>
					{periodName(period)}
				</Button>
			{/each}
		</nav>
	{/if}
	{#if bandsShown}
		{#if bandsFailed}
			<Alert.Root>
				<Alert.Title>The lanes along time can't be shown</Alert.Title>
				<Alert.Description>
					{bandsFailed}
					<Button
						variant="outline"
						size="sm"
						class="mt-2 pointer-coarse:h-11"
						onclick={() => (attempt += 1)}
					>
						Try again
					</Button>
				</Alert.Description>
			</Alert.Root>
		{:else if bandsNow}
			<TimelineBands
				{columns}
				bands={bandsNow}
				lane={choices.lane}
				period={within}
				onchoose={(lane, period) => choose({ lane, within: period })}
			/>
		{:else}
			<div class="flex justify-center py-8"><Spinner /></div>
		{/if}
	{/if}
	{#if (oneAtATime || alongTime) && columns.length}
		<NativeSelect.Root
			aria-label="Lane"
			class="w-full md:w-auto pointer-coarse:h-11"
			value={inView ? columnKey(inView) : ''}
			onchange={(event) => choose({ lane: event.currentTarget.value || null })}
		>
			<NativeSelect.Option value="">Every lane</NativeSelect.Option>
			{#each columns as column (columnKey(column))}
				<NativeSelect.Option value={columnKey(column)}>
					{column.kind === 'rest' ? column.name : `${column.name} (${datesIn(column.count)})`}
				</NativeSelect.Option>
			{/each}
		</NativeSelect.Root>
	{/if}
	{#if bars.length > 1 && !(bandsShown && !bandsFailed)}
		<TimelineChart {bars} onchoose={(period) => choose({ within: period })} />
	{/if}
	{#if fieldGone}
		<Alert.Root>
			<Alert.Title>The date chosen here is no longer there</Alert.Title>
			<Alert.Description>
				Its field may have been deleted or archived.
				<Button
					variant="outline"
					size="sm"
					class="mt-2 pointer-coarse:h-11"
					onclick={() => choose({ field: null })}
				>
					Show every date
				</Button>
			</Alert.Description>
		</Alert.Root>
	{:else if listFailed}
		{@render failure("Couldn't read these dates.")}
	{:else if list.rows.length > 0}
		<div class={['transition-opacity', list.loading && !list.loadingMore && 'opacity-60']}>
			{#if choices.lanes?.layout === 'columns' && !oneAtATime && columns.length}
				<TimelineLanes
					events={list.rows}
					{columns}
					{relationships}
					{itemTypes}
					within={list.rowsFor?.within ?? null}
				/>
			{:else}
				<TimelineEvents
					events={list.rows}
					{relationships}
					{itemTypes}
					within={list.rowsFor?.within ?? null}
					also={alsoUnder}
				/>
			{/if}
		</div>
	{:else if !list.loading}
		<p class="text-muted-foreground">
			{#if within}
				Nothing here in {periodName(within)}.
			{:else if narrowed || field}
				Nothing that matches has a date.
			{:else}
				{nothing}
			{/if}
		</p>
	{/if}
	{#if !listFailed && !fieldGone}
		<ListFoot
			loading={list.loading}
			hasMore={list.hasMore}
			failed={list.nextFailed}
			rows={list.rows.length}
			noun="date"
			total={count}
			onload={() => void list.loadMore()}
			onretry={() => void list.retry()}
		/>
	{/if}
	{#if summary.undated > 0 && !fieldGone}
		<Button
			variant="link"
			class="self-start px-0 text-muted-foreground pointer-coarse:h-11"
			aria-haspopup="dialog"
			onclick={() => (undatedOpen = true)}
		>
			{undatedLine(summary.undated, summary.undated_capped, fieldName)}
		</Button>
	{/if}
{/if}

{#if choices.lanes && lanesNow}
	<LaneOptions
		bind:open={lanesOpen}
		choice={choices.lanes}
		lanes={lanesNow.lanes}
		more={lanesNow.more}
		name={nameOf}
		{noneName}
		onchange={(lanes) => choose({ lanes })}
	/>
{/if}

<ResponsiveDialog.Root bind:open={undatedOpen}>
	<ResponsiveDialog.Content title={fieldName ? `No “${fieldName}” date` : 'No date'} size="md">
		<ResponsiveDialog.Body>
			<ul class="divide-y">
				{#each undated.rows as item (item.id)}
					<li>
						<a
							href={resolve('/items/[id]', { id: item.id })}
							class="flex min-h-10 items-center text-sm font-medium [overflow-wrap:anywhere] underline-offset-4 hover:underline pointer-coarse:min-h-11"
						>
							{item.name}
						</a>
					</li>
				{/each}
			</ul>
			{#if undated.failed || undated.nextFailed}
				<p class="text-sm text-destructive" role="alert">
					{undated.failed ? "Couldn't read these items." : "Couldn't read any more."}
					<Button variant="outline" size="sm" onclick={() => void undated.retry()}>
						Try again
					</Button>
				</p>
			{/if}
			{#if undated.loading}
				<p class="flex items-center gap-2 py-2 text-sm text-muted-foreground" role="status">
					<Spinner class="size-4" aria-hidden="true" /> Loading…
				</p>
			{:else if undated.hasMore && !undated.nextFailed}
				<Button
					variant="outline"
					class="mt-2 pointer-coarse:h-11"
					onclick={() => void undated.loadMore()}
				>
					Show more
				</Button>
			{/if}
		</ResponsiveDialog.Body>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
