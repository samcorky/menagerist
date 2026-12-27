<script lang="ts">
	import { untrack } from 'svelte';
	import { resolve } from '$app/paths';
	import { ArrowDownUp } from '@lucide/svelte';
	import {
		listTimeline,
		listUndated,
		summariseTimeline,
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
	import TimelineChart from './timeline-chart.svelte';
	import TimelineEvents from './timeline-events.svelte';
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

	// Whose dates, as one string so that they are read again only when that changes.
	const whose = $derived(JSON.stringify({ query: { v: query.v, where: query.where }, field }));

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

	$effect(() => {
		void changes;
		void attempt;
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
		if (undatedOpen) untrack(() => void undated.load(whose));
	});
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
{:else if !summary || !relationships}
	<p class="flex items-center gap-2 text-muted-foreground" role="status">
		<Spinner class="size-4" aria-hidden="true" /> Finding dates…
	</p>
{:else}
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
		<DetailsMenu
			whose={JSON.parse(whose)}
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
	{#if bars.length > 1}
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
			<TimelineEvents
				events={list.rows}
				{relationships}
				{itemTypes}
				within={list.rowsFor?.within ?? null}
			/>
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
