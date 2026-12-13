<script lang="ts">
	import LocateFixed from '@lucide/svelte/icons/locate-fixed';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import type { MapTilesResponse } from '$lib/api/client';
	import { savedAreas } from '$lib/saved-areas.svelte';
	import { MIN_CORNERS, outlineOf } from './area-draw';
	import AreaMap from './AreaMap.svelte';
	import { currentPosition } from './device';
	import type { Point } from './maps';

	// What is in the drawing dialog. It is made afresh each time the dialog opens.
	let {
		tiles,
		onsaved,
		oncancel
	}: {
		tiles: MapTilesResponse;
		onsaved: (id: string) => void;
		oncancel: () => void;
	} = $props();

	let name = $state('');
	let corners = $state.raw<Point[]>([]);
	let here = $state.raw<Point | null>(null);
	let status = $state('');
	let locating = $state(false);
	let saving = $state(false);

	const outline = $derived(outlineOf(corners));

	async function locate() {
		locating = true;
		status = '';
		const found = await currentPosition();
		locating = false;
		if (typeof found === 'string') status = found;
		else here = { lat: found.lat, lon: found.lon };
	}

	async function save() {
		if (!outline || !name.trim() || saving) return;
		saving = true;
		status = '';
		const made = await savedAreas.create(name.trim(), outline);
		saving = false;
		if (typeof made === 'string') status = made;
		else onsaved(made.id);
	}
</script>

<ResponsiveDialog.Body class="mt-4 flex flex-col gap-3">
	<div class="flex flex-col gap-1.5">
		<Label for="area-name">Name</Label>
		<Input
			id="area-name"
			maxlength={200}
			placeholder="e.g. The top field"
			bind:value={name}
			onkeydown={(e) => {
				if (e.key !== 'Enter') return;
				e.preventDefault();
				void save();
			}}
		/>
	</div>
	<div class="flex flex-wrap items-center justify-between gap-2">
		<p class="text-sm text-muted-foreground" aria-live="polite">
			{#if corners.length < MIN_CORNERS}
				Click the map to add corners. {corners.length} of at least {MIN_CORNERS}.
			{:else}
				{corners.length} corners
			{/if}
		</p>
		<Button
			type="button"
			variant="outline"
			size="sm"
			class="pointer-coarse:h-11"
			disabled={locating}
			onclick={locate}
		>
			<LocateFixed aria-hidden="true" />
			{locating ? 'Finding you…' : 'Go to my position'}
		</Button>
	</div>
	<AreaMap {tiles} {corners} start={here} onchange={(next) => (corners = next)} />
	<p class="text-xs text-muted-foreground empty:hidden" role="status">{status}</p>
</ResponsiveDialog.Body>
<ResponsiveDialog.Footer>
	<Button type="button" variant="outline" onclick={oncancel}>Cancel</Button>
	<Button type="button" disabled={!outline || !name.trim() || saving} onclick={save}>
		{saving ? 'Saving…' : 'Save area'}
	</Button>
</ResponsiveDialog.Footer>
