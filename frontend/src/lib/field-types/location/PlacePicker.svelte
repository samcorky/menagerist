<script lang="ts">
	import { untrack } from 'svelte';
	import LocateFixed from '@lucide/svelte/icons/locate-fixed';
	import Search from '@lucide/svelte/icons/search';
	import type { PlaceResponse } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { currentPosition } from './device';
	import { areaOf, pointOf, roundCoordinate } from './format';
	import { addressAt, findPlaces, outlineOf } from './lookup';
	import { addressLookup, areaLookup, mapSource } from './map-source';
	import { parsePosition, whyUnreadable, type Position } from './parse';
	import { addressOf, type ChosenPlace } from './chosen-place';
	import PlaceMap from './PlaceMap.svelte';

	// What is in the place picker. It is made afresh each time the dialog opens, so closing
	// without using a place leaves the value as it was.
	let {
		value,
		named,
		onuse,
		oncancel
	}: {
		value: ChosenPlace | null;
		/** Whether the place keeps a name, which a search condition does not. */
		named: boolean;
		onuse: (place: ChosenPlace) => void;
		oncancel: () => void;
	} = $props();

	const given = untrack(() => value);
	let point = $state(pointOf(given));
	let name = $state(given?.label ?? '');
	let source = $state(given?.source);
	let accuracy = $state(given?.accuracy_m);
	// The outline belongs to the place found, and goes when the pin moves off it.
	let area = $state(given?.area);
	// The lookup's address parts belong to the position, as the outline does.
	let address = $state(addressOf(given));
	// A name the lookup gave belongs to its position, and goes when the pin moves off it.
	let nameFromLookup = $state(given?.source === 'lookup');

	let text = $state('');
	let found = $state<PlaceResponse[]>([]);
	let status = $state('');
	let busy = $state<'search' | 'locate' | 'address' | 'outline' | null>(null);
	let lookup = $state(false);
	void addressLookup().then((on) => (lookup = on));

	function moveTo(to: Position, from?: ChosenPlace['source']) {
		point = { lat: roundCoordinate(to.lat), lon: roundCoordinate(to.lon) };
		source = from;
		area = undefined;
		address = {};
		accuracy = to.accuracy ? String(Math.round(to.accuracy)) : undefined;
		if (nameFromLookup) {
			name = '';
			nameFromLookup = false;
		}
	}

	const onGlobe = ({ lat, lon }: Position) => Math.abs(lat) <= 90 && Math.abs(lon) <= 180;

	// Coordinates, links and codes are read as they are typed; nothing is sent for them.
	function typed(next: string) {
		text = next;
		found = [];
		status = '';
		const read = parsePosition(next);
		if (!read) status = whyUnreadable(next);
		else if (!onGlobe(read)) {
			status = 'Latitude runs from -90 to 90, and longitude from -180 to 180.';
		} else moveTo(read);
	}

	// Only when asked: words leave the server for the lookup service.
	async function find() {
		if (!text.trim() || busy || parsePosition(text)) return;
		if (!lookup) {
			status = whyUnreadable(text) || 'Paste a map link, coordinates or a Plus Code.';
			return;
		}
		busy = 'search';
		status = '';
		const answer = await findPlaces(text);
		busy = null;
		if (typeof answer === 'string') status = answer;
		else if (answer.length === 0) status = 'No places found. Try other words.';
		else found = answer;
	}

	async function pick(place: PlaceResponse) {
		moveTo(place, 'lookup');
		name = place.label;
		address = addressOf(place);
		nameFromLookup = true;
		found = [];
		text = '';
		if (!(await areaLookup())) return;
		const picked = point;
		busy = 'outline';
		const outline = await outlineOf(place);
		if (busy === 'outline') busy = null;
		// The pin may have been moved while the answer was on its way.
		if (outline && point === picked) area = outline;
	}

	async function locate() {
		busy = 'locate';
		status = '';
		const here = await currentPosition();
		busy = null;
		if (typeof here === 'string') status = here;
		else moveTo(here, 'device');
	}

	async function nameIt() {
		if (!point) return;
		busy = 'address';
		status = '';
		const answer = await addressAt(point.lat, point.lon);
		busy = null;
		if (typeof answer === 'string') status = answer;
		else if (!answer) status = 'There is no address at that position.';
		else {
			name = answer.label;
			address = addressOf(answer);
			nameFromLookup = true;
		}
	}

	function use() {
		if (!point) return;
		onuse({
			lat: String(point.lat),
			lon: String(point.lon),
			...(name.trim() && { label: name.trim() }),
			...(source && { source }),
			...(accuracy && { accuracy_m: accuracy }),
			...(area && { area }),
			...address
		});
	}
</script>

<ResponsiveDialog.Body class="mt-4 flex flex-col gap-3">
	<div class="flex gap-2">
		<Input
			class="min-w-0 flex-1"
			placeholder={lookup ? 'Search, or paste a map link' : 'Map link or 51.5074, -0.1278'}
			aria-label={lookup ? 'Search or paste a position' : 'Position'}
			value={text}
			oninput={(e) => typed(e.currentTarget.value)}
			onkeydown={(e) => {
				if (e.key !== 'Enter') return;
				e.preventDefault();
				void find();
			}}
		/>
		{#if lookup}
			<Button
				type="button"
				variant="outline"
				class="pointer-coarse:h-11"
				disabled={busy !== null || !text.trim()}
				onclick={find}
			>
				<Search aria-hidden="true" />
				{busy === 'search' ? 'Searching…' : 'Find'}
			</Button>
		{/if}
	</div>
	<p class="text-xs text-muted-foreground empty:hidden" role="status">
		{busy === 'outline' ? 'Finding its outline…' : status}
	</p>
	{#if found.length}
		<p class="text-xs text-muted-foreground">Place data © OpenStreetMap contributors</p>
		<ul class="flex flex-col rounded-md border" aria-label="Places found">
			{#each found as place (`${place.lat},${place.lon},${place.label}`)}
				<li class="border-b last:border-b-0">
					<button
						type="button"
						class="w-full px-3 py-2 text-left text-sm hover:bg-muted pointer-coarse:min-h-11"
						onclick={() => pick(place)}
					>
						{place.label}
					</button>
				</li>
			{/each}
		</ul>
	{/if}

	{#await mapSource() then tiles}
		{#if tiles}
			<PlaceMap
				{tiles}
				{point}
				area={areaOf({ area })}
				label="Map to put the pin on"
				onmove={(to) => moveTo(to)}
			/>
		{/if}
	{/await}

	<div class="flex flex-wrap items-center justify-between gap-2">
		<p class="text-sm" aria-live="polite" data-testid="chosen-position">
			{point ? `${point.lat}, ${point.lon}` : 'No position yet'}
		</p>
		<Button
			type="button"
			variant="outline"
			class="pointer-coarse:h-11"
			disabled={busy !== null}
			onclick={locate}
		>
			<LocateFixed aria-hidden="true" />
			{busy === 'locate' ? 'Finding you…' : 'Use my position'}
		</Button>
	</div>

	{#if named}
		<div class="flex flex-col gap-1.5">
			<Label for="place-name">Place name (optional)</Label>
			<div class="flex flex-wrap gap-2">
				<Input
					id="place-name"
					class="min-w-48 flex-1"
					value={name}
					oninput={(e) => {
						name = e.currentTarget.value;
						nameFromLookup = false;
					}}
				/>
				{#if lookup && point}
					<Button
						type="button"
						variant="outline"
						class="pointer-coarse:h-11"
						disabled={busy !== null}
						onclick={nameIt}
					>
						{busy === 'address' ? 'Finding…' : 'Find address'}
					</Button>
				{/if}
			</div>
		</div>
	{/if}
</ResponsiveDialog.Body>
<ResponsiveDialog.Footer>
	<Button type="button" variant="outline" onclick={oncancel}>Cancel</Button>
	<Button type="button" disabled={!point || busy === 'outline'} onclick={use}>
		Use this place
	</Button>
</ResponsiveDialog.Footer>
