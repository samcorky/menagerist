<script lang="ts">
	import { ArrowDownUp } from '@lucide/svelte';
	import {
		listTimeline,
		summariseTimeline,
		type EdgeTypeResponse,
		type NodeTypeResponse
	} from '$lib/api/client';
	import type { TimelineEventResponse } from '$lib/api/client';
	import ListFoot from '$lib/components/list-foot.svelte';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import { PagedList } from '$lib/paged-list.svelte';
	import { hasConnectedDates, setConnectedDates } from './connected';
	import DetailsMenu from './details-menu.svelte';
	import { connectionParams, NONE_SHOWN, setShownFor, shownFor, type Shown } from './details';
	import TimelineEvents from './timeline-events.svelte';

	// One item's dates and those of its connections, in order: a poster gaining its signatures.
	let {
		itemId,
		itemType,
		connected,
		refreshKey,
		relationships,
		itemTypes
	}: {
		itemId: string;
		itemType: string | null;
		/** Whether the item has connections. */
		connected: boolean;
		/** Changes when the item or its connections do, to read them again. */
		refreshKey: unknown;
		relationships: readonly EdgeTypeResponse[];
		itemTypes: readonly NodeTypeResponse[];
	} = $props();

	const uid = $props.id();
	let newestFirst = $state(false);
	let included = $derived(hasConnectedDates(itemType));
	// Only the dates of connected items have connections to say.
	let shown = $derived(shownFor(itemType));
	const connections = $derived(included ? shown : NONE_SHOWN);
	type Asked = {
		about: string;
		order: 'asc' | 'desc';
		connected: boolean;
		connections: Shown;
	};
	const list = new PagedList<TimelineEventResponse, Asked>(async ({ after, params }) => {
		const { connections, ...rest } = params;
		const { data, error, response } = await listTimeline({
			body: { ...rest, ...connectionParams(connections), cursor: after, limit: 50 }
		});
		return { data: data?.events, error, response, cursor: data?.next_cursor };
	});

	let read = '';
	$effect(() => {
		void refreshKey;
		const params = { about: itemId, order, connected: included, connections };
		// Another item's dates go at once; the same one's stay until they are read again.
		void list.load(params, { keepRows: read === itemId });
		read = itemId;
	});

	// How many dates connected items would add, whether or not they are shown, so that the choice
	// stays where it is while the dates are read.
	let offer = $state.raw({ about: '', dates: 0 });
	const addable = $derived(offer.about === itemId ? offer.dates : 0);
	async function countDates(about: string, connected: boolean): Promise<number> {
		const { data, error } = await summariseTimeline({
			body: { about, connected, scale: 'decade' }
		});
		if (!data) throw error;
		return data.periods.reduce((sum, { count }) => sum + count, 0);
	}
	$effect(() => {
		void refreshKey;
		const about = itemId;
		if (!connected) {
			offer = { about, dates: 0 };
			return;
		}
		let stale = false;
		Promise.all([countDates(about, true), countDates(about, false)]).then(
			([every, own]) => {
				if (!stale) offer = { about, dates: every - own };
			},
			// Without the offer the timeline is still right.
			() => undefined
		);
		return () => {
			stale = true;
		};
	});

	const order = $derived(newestFirst ? ('desc' as const) : ('asc' as const));
	// Turned round, or asked for more, but not read so: what is shown is not what it says.
	const turnFailed = $derived(
		list.nextFailed &&
			(list.rowsFor?.order !== order ||
				list.rowsFor.connected !== included ||
				JSON.stringify(list.rowsFor.connections) !== JSON.stringify(connections))
	);
	// A lone date of the item's own is on the page already, and is no timeline.
	const worthIt = $derived(
		list.rows.length > 1 ||
			list.rows.some((event) => event.connection_id || event.item.id !== itemId)
	);
</script>

{#if worthIt || addable > 0}
	<Card.Root data-testid="item-timeline">
		<Card.Header>
			<Card.Title class="font-heading">Timeline</Card.Title>
			{#if list.rows.length > 1 || included}
				<Card.Action class="flex flex-wrap justify-end gap-1">
					{#if included}
						<DetailsMenu
							whose={{ about: itemId, connected: true }}
							{shown}
							{relationships}
							variant="ghost"
							onchange={(next) => {
								shown = next;
								setShownFor(itemType, next);
							}}
						/>
					{/if}
					{#if list.rows.length > 1}
						<Button
							variant="ghost"
							size="sm"
							class="pointer-coarse:h-11"
							onclick={() => (newestFirst = !newestFirst)}
						>
							<ArrowDownUp aria-hidden="true" />
							{newestFirst ? 'Newest first' : 'Oldest first'}
						</Button>
					{/if}
				</Card.Action>
			{/if}
		</Card.Header>
		<Card.Content class="space-y-4">
			{#if addable > 0}
				<div class="flex items-center gap-2 pointer-coarse:min-h-11">
					<Checkbox
						id="{uid}-connected"
						bind:checked={
							() => included,
							(on) => {
								included = on;
								setConnectedDates(itemType, on);
							}
						}
					/>
					<Label for="{uid}-connected" class="font-normal">Dates of connected items</Label>
				</div>
			{/if}
			{#if turnFailed || list.failed}
				<p class="text-sm text-destructive" role="alert">
					Couldn't read these dates.
					<Button variant="outline" size="sm" onclick={() => void list.retry()}>Try again</Button>
				</p>
			{:else}
				<TimelineEvents events={list.rows} {relationships} {itemTypes} about={itemId} />
				{#if list.hasMore || list.nextFailed}
					<ListFoot
						loading={list.loading}
						hasMore={list.hasMore}
						failed={list.nextFailed}
						rows={list.rows.length}
						noun="date"
						onload={() => void list.loadMore()}
						onretry={() => void list.retry()}
					/>
				{/if}
			{/if}
		</Card.Content>
	</Card.Root>
{:else if list.failed}
	<Alert.Root variant="destructive">
		<Alert.Title>Couldn't load this item's timeline</Alert.Title>
		<Alert.Description>
			<Button
				variant="outline"
				size="sm"
				class="mt-2 pointer-coarse:h-11"
				onclick={() => void list.retry()}
			>
				Try again
			</Button>
		</Alert.Description>
	</Alert.Root>
{/if}
