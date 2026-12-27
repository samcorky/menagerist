<script lang="ts">
	import { ArrowDown, ArrowUp } from '@lucide/svelte';
	import type { TimelineLaneCountResponse } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import {
		LANE_ORDERS,
		MOST_LANES,
		newLanes,
		readLayout,
		type LaneChoice,
		type LaneOrder
	} from './lanes';

	// How a timeline's lanes are shown: side by side or one at a time, in what order, how many,
	// and which. A change is shown at once.
	let {
		open = $bindable(false),
		choice,
		lanes,
		more,
		name,
		noneName,
		onchange
	}: {
		open?: boolean;
		choice: LaneChoice;
		/** The lanes there are, the busiest first. */
		lanes: readonly TimelineLaneCountResponse[];
		/** How many more there are than were read. */
		more: number;
		name: (lane: TimelineLaneCountResponse) => string;
		/** What the lane of events in no other is called. */
		noneName: string;
		onchange: (choice: LaneChoice) => void;
	} = $props();

	// The lanes' boxes are told apart by where they are, as a key can be any text.
	const uid = $props.id();
	let search = $state('');
	const named = $derived(lanes.filter((lane) => lane.key !== null));
	// The chosen first, in their order, then the rest as found.
	const listed = $derived(
		[
			...choice.shown.flatMap((key) => named.filter((lane) => lane.key === key)),
			...named.filter((lane) => !choice.shown.includes(lane.key ?? ''))
		].filter((lane) => name(lane).toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()))
	);

	const change = (changed: Partial<LaneChoice>) => onchange({ ...choice, ...changed });

	function tick(key: string, on: boolean) {
		change({ shown: on ? [...choice.shown, key] : choice.shown.filter((k) => k !== key) });
	}

	function move(key: string, by: -1 | 1) {
		const shown = [...choice.shown];
		const at = shown.indexOf(key);
		const to = at + by;
		if (at < 0 || to < 0 || to >= shown.length) return;
		[shown[at], shown[to]] = [shown[to], shown[at]];
		change({ shown, order: 'own' });
	}

	const count = (n: number) => `${n.toLocaleString('en-GB')} ${n === 1 ? 'date' : 'dates'}`;
</script>

<ResponsiveDialog.Root bind:open>
	<ResponsiveDialog.Content title="Lane options" size="md">
		<ResponsiveDialog.Body class="space-y-5">
			<div class="grid gap-4 sm:grid-cols-2">
				<div class="space-y-1.5">
					<Label for="lane-layout">Show lanes</Label>
					<NativeSelect.Root
						id="lane-layout"
						class="w-full pointer-coarse:h-11"
						value={choice.layout}
						onchange={(event) => change({ layout: readLayout(event.currentTarget.value) })}
					>
						<NativeSelect.Option value="columns">Side by side</NativeSelect.Option>
						<NativeSelect.Option value="bands">Along time</NativeSelect.Option>
						<NativeSelect.Option value="one">One at a time</NativeSelect.Option>
					</NativeSelect.Root>
					<p class="text-xs text-muted-foreground">A phone shows one at a time.</p>
				</div>
				<div class="space-y-1.5">
					<Label for="lane-order">Order</Label>
					<NativeSelect.Root
						id="lane-order"
						class="w-full pointer-coarse:h-11"
						value={choice.order}
						onchange={(event) => change({ order: event.currentTarget.value as LaneOrder })}
					>
						{#each Object.entries(LANE_ORDERS) as [value, label] (value)}
							<NativeSelect.Option {value}>{label}</NativeSelect.Option>
						{/each}
					</NativeSelect.Root>
				</div>
				<div class="space-y-1.5">
					<Label for="lane-most">Most lanes</Label>
					<NativeSelect.Root
						id="lane-most"
						class="w-full pointer-coarse:h-11"
						value={String(choice.most)}
						onchange={(event) => change({ most: Number(event.currentTarget.value) })}
					>
						{#each Array.from({ length: MOST_LANES }, (_, n) => n + 1) as most (most)}
							<NativeSelect.Option value={String(most)}>{most}</NativeSelect.Option>
						{/each}
					</NativeSelect.Root>
				</div>
				<div class="space-y-2 pt-1">
					<div class="flex items-center gap-2 pointer-coarse:min-h-11">
						<Checkbox
							id="lane-rest"
							checked={choice.rest}
							onCheckedChange={(rest) => change({ rest })}
						/>
						<Label for="lane-rest" class="font-normal">Put the rest in Everything else</Label>
					</div>
					<div class="flex items-center gap-2 pointer-coarse:min-h-11">
						<Checkbox
							id="lane-none"
							checked={choice.none}
							onCheckedChange={(none) => change({ none })}
						/>
						<Label for="lane-none" class="font-normal">Show “{noneName}”</Label>
					</div>
				</div>
			</div>

			<fieldset class="space-y-2">
				<legend class="text-sm font-medium">Which lanes</legend>
				<p class="text-xs text-muted-foreground">
					{choice.shown.length
						? `${choice.shown.length.toLocaleString('en-GB')} chosen.`
						: 'None chosen: the first by the order above are shown.'}
					{more > 0 ? ` Only the busiest ${named.length.toLocaleString('en-GB')} are listed.` : ''}
				</p>
				<Input
					type="search"
					placeholder="Find a lane"
					aria-label="Find a lane"
					class="pointer-coarse:h-11"
					bind:value={search}
				/>
				<ul class="max-h-72 divide-y overflow-y-auto rounded-md border">
					{#each listed as lane, n (lane.key)}
						{const key = $derived(lane.key ?? '')}
						{const at = $derived(choice.shown.indexOf(key))}
						<li class="flex items-center gap-2 px-2 py-1 pointer-coarse:min-h-11">
							<Checkbox
								id={`${uid}-lane-${n}`}
								checked={at >= 0}
								onCheckedChange={(on) => tick(key, on)}
							/>
							<Label
								for={`${uid}-lane-${n}`}
								class="min-w-0 flex-1 font-normal [overflow-wrap:anywhere]"
							>
								{name(lane)}
							</Label>
							<span class="text-xs text-muted-foreground">{count(lane.count)}</span>
							{#if at >= 0}
								<Button
									variant="ghost"
									size="icon"
									class="size-8 pointer-coarse:size-11"
									aria-label={`Move ${name(lane)} up`}
									disabled={at === 0}
									onclick={() => move(key, -1)}
								>
									<ArrowUp aria-hidden="true" />
								</Button>
								<Button
									variant="ghost"
									size="icon"
									class="size-8 pointer-coarse:size-11"
									aria-label={`Move ${name(lane)} down`}
									disabled={at === choice.shown.length - 1}
									onclick={() => move(key, 1)}
								>
									<ArrowDown aria-hidden="true" />
								</Button>
							{/if}
						</li>
					{:else}
						<li class="p-2 text-sm text-muted-foreground">No lane is called that.</li>
					{/each}
				</ul>
			</fieldset>
		</ResponsiveDialog.Body>
		<ResponsiveDialog.Footer>
			<Button variant="outline" onclick={() => onchange(newLanes(choice.by))}>
				Back to how it was
			</Button>
			<Button onclick={() => (open = false)}>Done</Button>
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
