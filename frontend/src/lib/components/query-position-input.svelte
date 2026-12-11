<script lang="ts">
	import { untrack } from 'svelte';
	import LocateFixed from '@lucide/svelte/icons/locate-fixed';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { currentPosition } from '$lib/field-types/location/device';
	import { roundCoordinate } from '$lib/field-types/location/format';
	import { addressLookup } from '$lib/field-types/location/map-source';
	import { parsePosition, whyUnreadable } from '$lib/field-types/location/parse';
	import PlaceSearch from '$lib/field-types/location/PlaceSearch.svelte';

	let {
		lat,
		lon,
		label,
		onchange
	}: {
		lat: number | undefined;
		lon: number | undefined;
		/** The accessible name of the box. */
		label: string;
		/** The position typed or found, or null while there is none to read. */
		onchange: (point: { lat: number; lon: number } | null) => void;
	} = $props();

	let draft = $state(
		untrack(() => (lat === undefined || lon === undefined ? '' : `${lat}, ${lon}`))
	);
	let locating = $state(false);
	let problem = $state('');

	function emit(point: { lat: number; lon: number } | null) {
		onchange(point && { lat: roundCoordinate(point.lat), lon: roundCoordinate(point.lon) });
	}

	function typed(text: string) {
		draft = text;
		problem = '';
		emit(parsePosition(text));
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

	function picked(place: { lat: number; lon: number }) {
		draft = `${roundCoordinate(place.lat)}, ${roundCoordinate(place.lon)}`;
		problem = '';
		emit(place);
	}

	const hint = $derived(problem || whyUnreadable(draft));
</script>

<Input
	class="h-9 min-w-48 flex-1"
	placeholder="Map link or 51.5074, -0.1278"
	aria-label={label}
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
<p class="basis-full text-xs text-muted-foreground empty:hidden" role="status">{hint}</p>
{#await addressLookup() then lookup}
	{#if lookup}
		<PlaceSearch label="{label}, search by name" onpick={picked} />
	{/if}
{/await}
