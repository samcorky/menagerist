<script lang="ts">
	import LocateFixed from '@lucide/svelte/icons/locate-fixed';
	import MapPin from '@lucide/svelte/icons/map-pin';
	import { Button } from '$lib/components/ui/button/index.js';
	import { currentPosition } from '$lib/field-types/location/device';
	import { roundCoordinate } from '$lib/field-types/location/format';
	import PlacePickerDialog from '$lib/field-types/location/PlacePickerDialog.svelte';

	let {
		lat,
		lon,
		label,
		onchange
	}: {
		lat: number | undefined;
		lon: number | undefined;
		/** What the position is for, in the name of its button. */
		label: string;
		onchange: (point: { lat: number; lon: number }) => void;
	} = $props();

	let choosing = $state(false);
	let locating = $state(false);
	let problem = $state('');
	// A search keeps only the position; the name is remembered while the row is on screen.
	let name = $state('');

	const position = $derived(lat === undefined || lon === undefined ? '' : `${lat}, ${lon}`);

	function emit(point: { lat: number; lon: number }, called = '') {
		name = called;
		problem = '';
		onchange({ lat: roundCoordinate(point.lat), lon: roundCoordinate(point.lon) });
	}

	async function nearMe() {
		locating = true;
		problem = '';
		const found = await currentPosition();
		locating = false;
		if (typeof found === 'string') problem = found;
		else emit(found);
	}
</script>

<span class="min-w-40 flex-1 text-sm wrap-break-word" data-testid="query-position">
	{#if position}
		{name ? `${name} (${position})` : position}
	{:else}
		<span class="text-muted-foreground">No position yet</span>
	{/if}
</span>
<Button
	type="button"
	variant="outline"
	size="sm"
	class="min-h-9"
	aria-label="{label}, choose place"
	onclick={() => (choosing = true)}
>
	<MapPin aria-hidden="true" />
	Choose place
</Button>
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
<p class="basis-full text-xs text-muted-foreground empty:hidden" role="status">{problem}</p>
<PlacePickerDialog
	bind:open={choosing}
	title="Choose a place"
	named={false}
	value={position ? { lat: String(lat), lon: String(lon) } : null}
	onuse={(place) => emit({ lat: Number(place.lat), lon: Number(place.lon) }, place.label)}
/>
