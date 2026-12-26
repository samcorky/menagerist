<script lang="ts">
	import { periodName, type Bar } from './words';

	// How many dates each period has, as bars that go to it when chosen.
	let { bars, onchoose }: { bars: readonly Bar[]; onchoose: (period: string) => void } = $props();

	const most = $derived(Math.max(1, ...bars.map((bar) => bar.count)));
	/** A year among years as it is, a month among months without its year. */
	const shortName = (period: string) =>
		period.length === 7 ? periodName(period, 'short').replace(/\s*\d{4}\s*-?/, '') : period;
	// With many bars only some have room for a name.
	const every = $derived(Math.ceil(bars.length / 12));
</script>

<ul
	class="flex h-28 items-stretch gap-0.5 overflow-x-auto overflow-y-hidden"
	aria-label="Dates by period"
>
	{#each bars as bar, index (bar.period)}
		<li class="flex min-w-3 flex-1 flex-col">
			<button
				type="button"
				class="group flex min-h-0 flex-1 flex-col justify-end rounded-sm focus-visible:ring-3 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset disabled:cursor-default"
				disabled={bar.count === 0}
				aria-label={`${periodName(bar.period)}: ${bar.count.toLocaleString('en-GB')} ${bar.count === 1 ? 'date' : 'dates'}`}
				title={`${periodName(bar.period)}: ${bar.count.toLocaleString('en-GB')}`}
				onclick={() => onchoose(bar.period)}
			>
				<span
					class="mx-auto w-full max-w-14 rounded-t-sm bg-primary/70 transition-colors group-enabled:group-hover:bg-primary"
					style:height={bar.count === 0 ? '1px' : `${Math.max(4, (bar.count / most) * 100)}%`}
				></span>
			</button>
			<span class="h-5 truncate pt-1 text-center text-xs text-muted-foreground" aria-hidden="true">
				{index % every === 0 ? shortName(bar.period) : ''}
			</span>
		</li>
	{/each}
</ul>
