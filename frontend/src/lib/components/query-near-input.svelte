<script lang="ts">
	import { untrack } from 'svelte';
	import { Input } from '$lib/components/ui/input/index.js';
	import QueryPositionInput from '$lib/components/query-position-input.svelte';
	import { preferences } from '$lib/preferences.svelte';
	import {
		DEFAULT_DISTANCE,
		distanceUnits,
		fromMetres,
		toMetres,
		UNIT_LABELS
	} from '$lib/query/place';
	import type { Value } from '$lib/query/types';

	let {
		value,
		label,
		onchange
	}: {
		/** The condition's value so far, which may be only partly filled in. */
		value: unknown;
		/** The row's accessible name for its value. */
		label: string;
		onchange: (value: Value) => void;
	} = $props();

	const units = $derived(distanceUnits(preferences.value('maps.distance_units')));
	const given = $derived(
		(typeof value === 'object' && value !== null ? value : {}) as {
			lat?: number;
			lon?: number;
			radius_m?: number;
		}
	);

	let point = $state(
		untrack(() =>
			given.lat === undefined || given.lon === undefined ? null : { lat: given.lat, lon: given.lon }
		)
	);
	let distance = $state(
		untrack(() =>
			String(
				given.radius_m === undefined ? DEFAULT_DISTANCE[units] : fromMetres(given.radius_m, units)
			)
		)
	);

	function emit() {
		const far = Number(distance);
		// What is filled in is kept; the row says what is missing and is not sent until then.
		onchange({
			...point,
			...(far > 0 && { radius_m: toMetres(far, units) })
		} as Value);
	}

	function moved(next: { lat: number; lon: number } | null) {
		point = next;
		emit();
	}

	function farther(text: string) {
		distance = text;
		emit();
	}
</script>

<div class="flex min-w-0 flex-wrap items-center gap-2">
	<Input
		type="number"
		inputmode="decimal"
		min="0"
		step="any"
		class="h-9 w-24"
		aria-label="{label}, distance in {UNIT_LABELS[units]}"
		value={distance}
		oninput={(e) => farther(e.currentTarget.value)}
	/>
	<span class="text-sm text-muted-foreground">{UNIT_LABELS[units]} of</span>
	<QueryPositionInput lat={given.lat} lon={given.lon} label="{label}, position" onchange={moved} />
</div>
