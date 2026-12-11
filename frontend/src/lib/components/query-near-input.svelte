<script lang="ts">
	import { untrack } from 'svelte';
	import LocateFixed from '@lucide/svelte/icons/locate-fixed';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { currentPosition } from '$lib/field-types/location/device';
	import { roundCoordinate } from '$lib/field-types/location/format';
	import { parsePosition, whyUnreadable } from '$lib/field-types/location/parse';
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

	const positionText = () =>
		given.lat === undefined || given.lon === undefined ? '' : `${given.lat}, ${given.lon}`;

	let draft = $state(untrack(positionText));
	let distance = $state(
		untrack(() =>
			String(
				given.radius_m === undefined ? DEFAULT_DISTANCE[units] : fromMetres(given.radius_m, units)
			)
		)
	);
	let locating = $state(false);
	let problem = $state('');

	function emit(point: { lat: number; lon: number } | null) {
		const far = Number(distance);
		// What is filled in is kept; the row says what is missing and is not sent until then.
		onchange({
			...(point && { lat: roundCoordinate(point.lat), lon: roundCoordinate(point.lon) }),
			...(far > 0 && { radius_m: toMetres(far, units) })
		} as Value);
	}

	function typed(text: string) {
		draft = text;
		problem = '';
		emit(parsePosition(text));
	}

	function farther(text: string) {
		distance = text;
		emit(parsePosition(draft));
	}

	async function nearMe() {
		locating = true;
		problem = '';
		const found = await currentPosition();
		locating = false;
		if (typeof found === 'string') {
			problem = found;
			return;
		}
		draft = `${roundCoordinate(found.lat)}, ${roundCoordinate(found.lon)}`;
		emit(found);
	}

	const hint = $derived(problem || whyUnreadable(draft));
</script>

<div class="flex min-w-0 flex-col gap-2">
	<div class="flex flex-wrap items-center gap-2">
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
		<Input
			class="h-9 min-w-48 flex-1"
			placeholder="Map link or 51.5074, -0.1278"
			aria-label="{label}, position"
			value={draft}
			oninput={(e) => typed(e.currentTarget.value)}
		/>
		<Button
			type="button"
			variant="outline"
			size="sm"
			class="min-h-9"
			disabled={locating}
			onclick={nearMe}
		>
			<LocateFixed aria-hidden="true" />
			{locating ? 'Finding you…' : 'Near me'}
		</Button>
	</div>
	<p class="text-xs text-muted-foreground empty:hidden" role="status">{hint}</p>
</div>
