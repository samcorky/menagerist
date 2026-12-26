<script lang="ts">
	import { ArrowDownUp } from '@lucide/svelte';
	import { listTimeline, type EdgeTypeResponse, type NodeTypeResponse } from '$lib/api/client';
	import type { TimelineEventResponse } from '$lib/api/client';
	import ListFoot from '$lib/components/list-foot.svelte';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { PagedList } from '$lib/paged-list.svelte';
	import TimelineEvents from './timeline-events.svelte';

	// One item's dates and those of its connections, in order: a poster gaining its signatures.
	let {
		itemId,
		refreshKey,
		relationships,
		itemTypes
	}: {
		itemId: string;
		/** Changes when the item or its connections do, to read them again. */
		refreshKey: unknown;
		relationships: readonly EdgeTypeResponse[];
		itemTypes: readonly NodeTypeResponse[];
	} = $props();

	let newestFirst = $state(false);
	const list = new PagedList<TimelineEventResponse, { about: string; order: 'asc' | 'desc' }>(
		async ({ after, params }) => {
			const { data, error, response } = await listTimeline({
				body: { ...params, cursor: after, limit: 50 }
			});
			return { data: data?.events, error, response, cursor: data?.next_cursor };
		}
	);

	let read = '';
	$effect(() => {
		void refreshKey;
		const params = { about: itemId, order };
		// Another item's dates go at once; the same one's stay until they are read again.
		void list.load(params, { keepRows: read === itemId });
		read = itemId;
	});

	const order = $derived(newestFirst ? ('desc' as const) : ('asc' as const));
	// Turned round but not read that way: what is shown is not in the order it says.
	const turnFailed = $derived(list.nextFailed && list.rowsFor?.order !== order);
	// A lone date of the item's own is on the page already, and is no timeline.
	const worthIt = $derived(list.rows.length > 1 || list.rows.some((event) => event.connection_id));
</script>

{#if worthIt}
	<Card.Root data-testid="item-timeline">
		<Card.Header>
			<Card.Title class="font-heading">Timeline</Card.Title>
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
		</Card.Header>
		<Card.Content class="space-y-4">
			{#if turnFailed}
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
