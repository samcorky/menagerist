<script lang="ts">
	import { Minus, Plus } from '@lucide/svelte';
	import type { TimelineBandResponse } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button';
	import { dotsOf, scaleFor, spanOfBands, ticksOf } from './bands';
	import { columnKey, type Column } from './lanes';
	import { periodName } from './words';

	// Lanes along time, a band each, so gaps and overlaps show across decades. Close dates
	// are counted together in a dot until zoomed in; choosing one goes to its dates.
	let {
		columns,
		bands,
		lane = null,
		period = null,
		onchoose
	}: {
		columns: readonly Column[];
		/** Each column's counts, in the same order. */
		bands: readonly TimelineBandResponse[];
		/** The column and period chosen, if any. */
		lane?: string | null;
		period?: string | null;
		onchoose: (lane: string | null, period: string | null) => void;
	} = $props();

	const NAME = 176;
	// Room at each end of the track, for the dots and years there.
	const PAD = 24;
	const MOST_ZOOM = 6;
	let zoom = $state(0);
	let width = $state(0);

	const span = $derived(spanOfBands(bands));
	const years = $derived(span ? span.to - span.from : 1);
	// The track fits the space there is, then doubles with each step in.
	const track = $derived(Math.max(width - NAME - 2 - 2 * PAD, 240) * 2 ** zoom);
	const perYear = $derived(track / years);
	const scale = $derived(scaleFor(perYear));
	const ticks = $derived(span ? ticksOf(span.from, span.to, perYear, scale) : []);
	const left = (at: number) => PAD + (at - (span?.from ?? 0)) * perYear;

	const rows = $derived(
		columns
			.map((column, n) => ({
				column,
				key: columnKey(column),
				count: bands[n]?.count ?? 0,
				dots: dotsOf(bands[n]?.periods ?? [], scale)
			}))
			.map((row) => ({ ...row, split: row.dots.some((dot) => dot.whole) }))
	);
	const most = $derived(Math.max(1, ...rows.flatMap((row) => row.dots.map((dot) => dot.count))));
	// Bigger for more dates, by area.
	const size = (count: number) => Math.round(12 + 16 * Math.sqrt(count / most));

	const dates = (n: number) => `${n.toLocaleString('en-GB')} ${n === 1 ? 'date' : 'dates'}`;
	const moreLanes = (n: number) =>
		`${n.toLocaleString('en-GB')} more ${n === 1 ? 'lane' : 'lanes'}`;
</script>

<div class="space-y-2" data-testid="timeline-bands">
	<div class="flex items-center justify-end gap-2">
		{#if span}
			<span class="text-sm text-muted-foreground">{span.from} to {span.to}</span>
		{/if}
		<Button
			variant="outline"
			size="icon"
			class="pointer-coarse:size-11"
			aria-label="Zoom out"
			disabled={zoom === 0}
			onclick={() => (zoom -= 1)}
		>
			<Minus aria-hidden="true" />
		</Button>
		<Button
			variant="outline"
			size="icon"
			class="pointer-coarse:size-11"
			aria-label="Zoom in"
			disabled={zoom === MOST_ZOOM}
			onclick={() => (zoom += 1)}
		>
			<Plus aria-hidden="true" />
		</Button>
	</div>
	<div class="overflow-x-auto rounded-lg border bg-card" bind:clientWidth={width}>
		<div style:width={`${NAME + track + 2 * PAD}px`}>
			<div class="flex border-b bg-muted/50" aria-hidden="true">
				<div
					class="sticky left-0 shrink-0 border-r bg-muted p-2 text-xs text-muted-foreground"
					style:width={`${NAME}px`}
				>
					Lane
				</div>
				<div class="relative h-8 grow text-xs text-muted-foreground">
					{#each ticks as year (year)}
						<span class="absolute top-2 -translate-x-1/2" style:left={`${left(year)}px`}>
							{year}
						</span>
					{/each}
				</div>
			</div>
			<ul aria-label="Lanes along time">
				{#each rows as row (row.key)}
					<li class="flex border-b last:border-b-0">
						<div class="sticky left-0 z-10 shrink-0 border-r bg-card p-3" style:width={`${NAME}px`}>
							<span class="block text-sm font-semibold [overflow-wrap:anywhere]">
								{row.column.name}
							</span>
							<span class="block text-xs text-muted-foreground">
								{dates(row.count)}{row.column.kind === 'rest'
									? ` · ${moreLanes(row.column.lanes)}`
									: ''}
							</span>
						</div>
						<div class={['relative grow', row.split ? 'min-h-24' : 'min-h-16']}>
							{#each ticks as year (year)}
								<span
									class="absolute inset-y-0 border-l border-dashed border-border/60"
									style:left={`${left(year)}px`}
									aria-hidden="true"
								></span>
							{/each}
							{#each row.dots as dot (dot.period)}
								{const chosen = $derived(lane === row.key && period === dot.period)}
								<button
									type="button"
									class={[
										'absolute flex -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border-2 border-card text-[10px] font-semibold ring-1 transition-shadow focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none',
										row.column.kind === 'lane'
											? 'bg-primary text-primary-foreground ring-primary/30'
											: 'bg-muted-foreground text-background ring-border',
										dot.whole && 'border-dashed',
										chosen && 'ring-3 ring-ring'
									]}
									style:left={`${left(dot.at)}px`}
									style:top={row.split ? (dot.whole ? '28%' : '68%') : '50%'}
									style:width={`${size(dot.count)}px`}
									style:height={`${size(dot.count)}px`}
									aria-label={`${row.column.name}, ${dot.whole ? 'the whole of ' : ''}${periodName(dot.period)}: ${dates(dot.count)}`}
									aria-pressed={chosen}
									onclick={() => (chosen ? onchoose(null, null) : onchoose(row.key, dot.period))}
								>
									{#if dot.count > 1 && size(dot.count) >= 18}{dot.count}{/if}
								</button>
							{/each}
						</div>
					</li>
				{/each}
			</ul>
		</div>
	</div>
</div>
