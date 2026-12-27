<script lang="ts">
	import type { EdgeTypeResponse, NodeTypeResponse, TimelineEventResponse } from '$lib/api/client';
	import { columnKey, placesOf, type Column } from './lanes';
	import TimelineEvent from './timeline-event.svelte';
	import { eventKey, periodName, underHeadings } from './words';

	// Dated events in lanes side by side, each period a row, so that the same moment lines up
	// across them. An event in two lanes is in both, and says so.
	let {
		events,
		columns,
		relationships,
		itemTypes,
		within = null
	}: {
		events: readonly TimelineEventResponse[];
		columns: readonly Column[];
		relationships: readonly EdgeTypeResponse[];
		itemTypes: readonly NodeTypeResponse[];
		within?: string | null;
	} = $props();

	const groups = $derived(
		underHeadings(events, within).map((group) => ({
			period: group.period,
			placed: group.events.map((event) => ({ event, places: placesOf(event, columns) }))
		}))
	);

	function alsoUnder(places: readonly Column[], here: Column): string | null {
		const others = places.filter((place) => place !== here).map((place) => place.name);
		return others.length ? `Also under ${others.join(', ')}` : null;
	}

	const lanesIn = (n: number) => `${n.toLocaleString('en-GB')} more ${n === 1 ? 'lane' : 'lanes'}`;
	const count = (n: number) => `${n.toLocaleString('en-GB')} ${n === 1 ? 'date' : 'dates'}`;
</script>

<div class="overflow-x-auto rounded-lg border" data-testid="timeline-lanes">
	<table class="w-full border-collapse text-left" style:min-width={`${5 + columns.length * 15}rem`}>
		<caption class="sr-only">Dates in lanes, a row for each period</caption>
		<thead class="bg-muted/50">
			<tr>
				<th scope="col" class="w-20 p-3 text-xs font-medium text-muted-foreground">
					<span class="sr-only">Period</span>
				</th>
				{#each columns as column (columnKey(column))}
					<th scope="col" class="border-l p-3 align-top">
						<span class="block text-sm font-semibold [overflow-wrap:anywhere]">{column.name}</span>
						<span class="block text-xs font-normal text-muted-foreground">
							{column.kind === 'rest' ? lanesIn(column.lanes) : count(column.count)}
						</span>
					</th>
				{/each}
			</tr>
		</thead>
		<tbody>
			{#each groups as group (group.period)}
				<tr class="border-t">
					<th scope="row" class="p-3 align-top font-heading text-base font-semibold">
						{periodName(group.period, 'short')}
					</th>
					{#each columns as column (columnKey(column))}
						<td class="border-l p-2 align-top">
							<ul class="space-y-2">
								{#each group.placed.filter( (one) => one.places.includes(column) ) as { event, places } (eventKey(event))}
									<li class="flex items-start gap-2 rounded-md border bg-card p-2">
										<TimelineEvent
											{event}
											{relationships}
											{itemTypes}
											period={group.period}
											also={alsoUnder(places, column)}
										/>
									</li>
								{/each}
							</ul>
						</td>
					{/each}
				</tr>
			{/each}
		</tbody>
	</table>
</div>
