<script lang="ts">
	import { untrack } from 'svelte';
	import LocateFixed from '@lucide/svelte/icons/locate-fixed';
	import MapIcon from '@lucide/svelte/icons/map';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import type { JsonSchemaProperty } from '$lib/schema-types';
	import { currentPosition } from './device';
	import { pointOf } from './format';
	import type { PlaceResponse } from '$lib/api/client';
	import { addressAt } from './lookup';
	import { addressLookup, mapSource } from './map-source';
	import type { Point } from './maps';
	import { positionParts, whyUnreadable } from './parse';
	import PlaceMap from './PlaceMap.svelte';
	import PlaceSearch from './PlaceSearch.svelte';

	let {
		value,
		onChange,
		ariaLabel,
		prop: _prop
	}: {
		value: unknown;
		onChange: (v: unknown) => void;
		ariaLabel: string;
		prop: JsonSchemaProperty;
	} = $props();

	let current = $derived(
		typeof value === 'object' && value !== null && !Array.isArray(value)
			? (value as Record<string, string>)
			: {}
	);

	function asText({ lat, lon }: Record<string, string>): string {
		return lon ? `${lat ?? ''}, ${lon}` : (lat ?? '');
	}

	let draft = $state(untrack(() => asText(current)));
	let locating = $state(false);
	let problem = $state('');
	let picking = $state(false);
	let naming = $state(false);

	// What the box says now, as numbers, for the pin.
	const point = $derived(pointOf({ lat: Number(current.lat), lon: Number(current.lon) }));

	function pinned(to: Point) {
		const parts = positionParts(`${to.lat}, ${to.lon}`);
		draft = asText(parts);
		problem = '';
		emit(parts, current.label ?? '');
	}

	function found(place: PlaceResponse) {
		const parts = positionParts(`${place.lat}, ${place.lon}`);
		draft = asText(parts);
		problem = '';
		onChange({ ...parts, label: place.label, source: 'lookup' });
	}

	/** Fill the place name from the position, which stays as it is. */
	async function nameIt() {
		if (!point) return;
		naming = true;
		problem = '';
		const answer = await addressAt(point.lat, point.lon);
		naming = false;
		if (typeof answer === 'string') problem = answer;
		else if (!answer) problem = 'There is no address at that position.';
		else relabelled(answer.label);
	}

	// Re-sync only when the value holds a position the box does not already say.
	$effect(() => {
		const { lat, lon } = current;
		const said = positionParts(untrack(() => draft));
		if (said.lat !== lat || said.lon !== lon) draft = asText(untrack(() => current));
	});

	function emit(parts: Record<string, string>, label: string) {
		onChange(label ? { ...parts, label } : parts);
	}

	function typed(text: string) {
		draft = text;
		problem = '';
		emit(positionParts(text), current.label ?? '');
	}

	function relabelled(label: string) {
		const { label: _, ...position } = current;
		emit(position, label);
	}

	/** On leaving the box, show the point that was read from it. */
	function settle() {
		const parts = positionParts(draft);
		if (parts.lon) draft = asText(parts);
	}

	async function locate() {
		locating = true;
		problem = '';
		const found = await currentPosition();
		locating = false;
		if (typeof found === 'string') {
			problem = found;
			return;
		}
		const parts = positionParts(`geo:${found.lat},${found.lon};u=${found.accuracy ?? 0}`);
		draft = asText(parts);
		emit(parts, current.label ?? '');
	}

	const hint = $derived.by(() => {
		if (problem) return problem;
		const unreadable = whyUnreadable(draft);
		if (unreadable) return unreadable;
		if (current.label && !draft) return 'Add the position too, so it can be found by place.';
		return '';
	});
</script>

<div class="flex min-w-0 flex-1 flex-col gap-2">
	{#await addressLookup() then lookup}
		{#if lookup}
			<PlaceSearch label="{ariaLabel} search" onpick={found} />
		{/if}
	{/await}
	<div class="flex flex-wrap gap-2">
		<Input
			value={draft}
			oninput={(e) => typed((e.target as HTMLInputElement).value)}
			onblur={settle}
			class="min-w-48 flex-1"
			placeholder="Map link or 51.5074, -0.1278"
			aria-label="{ariaLabel} position"
		/>
		<Button
			type="button"
			variant="outline"
			class="pointer-coarse:h-11"
			disabled={locating}
			onclick={locate}
		>
			<LocateFixed aria-hidden="true" />
			{locating ? 'Finding you…' : 'Use my position'}
		</Button>
		{#await mapSource() then tiles}
			{#if tiles}
				<Button
					type="button"
					variant="outline"
					class="pointer-coarse:h-11"
					aria-expanded={picking}
					onclick={() => (picking = !picking)}
				>
					<MapIcon aria-hidden="true" />
					{picking ? 'Hide map' : 'Pick on map'}
				</Button>
			{/if}
		{/await}
	</div>
	{#if picking}
		{#await mapSource() then tiles}
			{#if tiles}
				<PlaceMap {tiles} {point} label="Map for {ariaLabel}" onmove={pinned} />
			{/if}
		{/await}
	{/if}
	<div class="flex flex-wrap gap-2">
		<Input
			value={current.label ?? ''}
			oninput={(e) => relabelled((e.target as HTMLInputElement).value)}
			class="min-w-48 flex-1"
			placeholder="Place name or address (optional)"
			aria-label="{ariaLabel} place"
		/>
		{#await addressLookup() then lookup}
			{#if lookup && point}
				<Button
					type="button"
					variant="outline"
					class="pointer-coarse:h-11"
					disabled={naming}
					onclick={nameIt}
				>
					{naming ? 'Finding…' : 'Find address'}
				</Button>
			{/if}
		{/await}
	</div>
	<p class="text-xs text-muted-foreground empty:hidden" role="status">{hint}</p>
</div>
