<script lang="ts">
	import { ArrowDownUp } from '@lucide/svelte';
	import {
		listTimeline,
		summariseTimeline,
		type EdgeResponse,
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
	import TimelineEvents from './timeline-events.svelte';

	// One item's dates and those of its connections, in order: a poster gaining its signatures.
	let {
		itemId,
		itemType,
		connections,
		refreshKey,
		relationships,
		itemTypes
	}: {
		itemId: string;
		itemType: string | null;
		/** The item's connections, to say how it is joined to an item whose date is shown. */
		connections: readonly EdgeResponse[];
		/** Changes when the item or its connections do, to read them again. */
		refreshKey: unknown;
		relationships: readonly EdgeTypeResponse[];
		itemTypes: readonly NodeTypeResponse[];
	} = $props();

	const uid = $props.id();
	let newestFirst = $state(false);
	let connected = $derived(hasConnectedDates(itemType));
	type Asked = { about: string; order: 'asc' | 'desc'; connected: boolean };
	const list = new PagedList<TimelineEventResponse, Asked>(async ({ after, params }) => {
		const { data, error, response } = await listTimeline({
			body: { ...params, cursor: after, limit: 50 }
		});
		return { data: data?.events, error, response, cursor: data?.next_cursor };
	});

	let read = '';
	$effect(() => {
		void refreshKey;
		const params = { about: itemId, order, connected };
		// Another item's dates go at once; the same one's stay until they are read again.
		void list.load(params, { keepRows: read === itemId });
		read = itemId;
	});

	// How many dates there would be with those of connected items, to offer them only if there are.
	let withConnected = $state(0);
	const anyConnections = $derived(connections.length > 0);
	$effect(() => {
		void refreshKey;
		const about = itemId;
		withConnected = 0;
		if (connected || !anyConnections) return;
		let stale = false;
		void summariseTimeline({ body: { about, connected: true, scale: 'decade' } })
			.then(({ data }) => {
				if (stale || !data) return;
				withConnected = data.periods.reduce((sum, { count }) => sum + count, 0);
			})
			// Without the offer the timeline is still right.
			.catch(() => undefined);
		return () => {
			stale = true;
		};
	});

	const order = $derived(newestFirst ? ('desc' as const) : ('asc' as const));
	// Turned round, or asked for more, but not read so: what is shown is not what it says.
	const turnFailed = $derived(
		list.nextFailed && (list.rowsFor?.order !== order || list.rowsFor.connected !== connected)
	);
	// A lone date of the item's own is on the page already, and is no timeline.
	const worthIt = $derived(
		list.rows.length > 1 ||
			list.rows.some((event) => event.connection_id || event.item.id !== itemId)
	);
	const offered = $derived(
		connected ||
			(!list.loading && withConnected > 0 && (list.hasMore || withConnected > list.rows.length))
	);
</script>

{#if worthIt || (offered && !connected)}
	<Card.Root data-testid="item-timeline">
		<Card.Header>
			<Card.Title class="font-heading">Timeline</Card.Title>
			{#if list.rows.length > 1}
				<Card.Action>
					<Button
						variant="ghost"
						size="sm"
						class="pointer-coarse:h-11"
						onclick={() => (newestFirst = !newestFirst)}
					>
						<ArrowDownUp aria-hidden="true" />
						{newestFirst ? 'Newest first' : 'Oldest first'}
					</Button>
				</Card.Action>
			{/if}
		</Card.Header>
		<Card.Content class="space-y-4">
			{#if offered}
				<div class="flex items-center gap-2 pointer-coarse:min-h-11">
					<Checkbox
						id="{uid}-connected"
						bind:checked={
							() => connected,
							(on) => {
								connected = on;
								setConnectedDates(itemType, on);
							}
						}
					/>
					<Label for="{uid}-connected" class="font-normal">Dates of connected items</Label>
				</div>
			{/if}
			{#if turnFailed}
				<p class="text-sm text-destructive" role="alert">
					Couldn't read these dates.
					<Button variant="outline" size="sm" onclick={() => void list.retry()}>Try again</Button>
				</p>
			{:else}
				<TimelineEvents
					events={list.rows}
					{relationships}
					{itemTypes}
					about={itemId}
					{connections}
				/>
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
