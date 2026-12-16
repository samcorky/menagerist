<script lang="ts">
	import MapPin from '@lucide/svelte/icons/map-pin';
	import MapPinOff from '@lucide/svelte/icons/map-pin-off';
	import { toast } from 'svelte-sonner';
	import { Button } from '$lib/components/ui/button/index.js';
	import { getMediaLocation, removeMediaLocation } from '$lib/api/client';
	import { errorMessage } from '$lib/api/errors';
	import { locationText } from '$lib/field-types/location/format';
	import { mapSource } from '$lib/field-types/location/map-source';
	import { mapApp, mapLink } from '$lib/field-types/location/maps';
	import PlaceMap from '$lib/field-types/location/PlaceMap.svelte';
	import {
		emptyPlaceField,
		photoPlaces,
		setPlace,
		type PlaceTarget
	} from '$lib/photo-place.svelte';
	import { preferences } from '$lib/preferences.svelte';

	// Where a picture says it was taken, read from its file when it is looked at, and a way to
	// take that out of the file. Shown on the viewer's dark panel; nothing at all when the
	// picture records no place.
	let {
		assetId,
		itemId,
		on = 'node'
	}: {
		assetId: string;
		/** The item, or the connection, the picture is kept on. */
		itemId: string;
		on?: PlaceTarget;
	} = $props();

	let point = $state<{ lat: number; lon: number } | null>(null);
	let confirming = $state(false);
	let removing = $state(false);

	// Somewhere on the item to keep it, if there is an empty location field.
	let field = $state<{ key: string; title: string } | null>(null);
	$effect(() => {
		void photoPlaces.set;
		const item = itemId;
		void emptyPlaceField(item, on).then((found) => {
			if (item === itemId) field = found;
		});
	});

	const app = $derived(mapApp(preferences.value('maps.map_app')));

	$effect(() => {
		const id = assetId;
		point = null;
		confirming = false;
		void getMediaLocation({ path: { asset_id: id } }).then((result) => {
			// The viewer may have moved on while the answer was on its way.
			if (id === assetId) point = result.data?.location ?? null;
		});
	});

	async function remove() {
		removing = true;
		const result = await removeMediaLocation({ path: { asset_id: assetId } });
		removing = false;
		confirming = false;
		if (result.error) {
			toast.error("Couldn't remove the location", { description: errorMessage(result.error) });
			return;
		}
		point = null;
		toast.success('Location removed from the picture');
	}

	const outline =
		'border-white/30 bg-transparent text-white hover:bg-white/10 hover:text-white pointer-coarse:h-11';
</script>

{#if point}
	<section aria-label="Where it was taken" class="space-y-2 border-t border-white/15 pt-3 text-sm">
		<h3 class="text-white/70">Taken at</h3>
		<p>{locationText(point, 'coordinates')}</p>
		{#await mapSource() then tiles}
			{#if tiles}
				<!-- The map's own keys must not also drive the viewer; Escape still closes it. -->
				<div
					role="presentation"
					class="text-foreground"
					onkeydown={(event) => event.key !== 'Escape' && event.stopPropagation()}
				>
					<PlaceMap {tiles} {point} label="Where it was taken, on a map" />
				</div>
			{/if}
		{/await}
		{#if confirming}
			<p class="text-white/70">The position is taken out of the file. It cannot be put back.</p>
			<div class="flex flex-wrap gap-2">
				<Button
					variant="outline"
					class="border-red-400/40 bg-transparent text-red-300 hover:bg-red-500/15 hover:text-red-200 pointer-coarse:h-11"
					disabled={removing}
					onclick={remove}
				>
					{removing ? 'Removing…' : 'Remove for good'}
				</Button>
				<Button variant="outline" class={outline} onclick={() => (confirming = false)}>
					Keep it
				</Button>
			</div>
		{:else}
			<div class="flex flex-wrap gap-2">
				<!-- eslint-disable svelte/no-navigation-without-resolve -- another site or the device's map app -->
				<Button
					href={mapLink(point, app)}
					variant="outline"
					class={outline}
					target={app === 'device' ? undefined : '_blank'}
					rel="noopener noreferrer"
				>
					<MapPin aria-hidden="true" /> Open in maps
				</Button>
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
				{#if field}
					<Button
						variant="outline"
						class={outline}
						onclick={() => point && setPlace(itemId, field!, point, on)}
					>
						<MapPin aria-hidden="true" /> Set {field.title}
					</Button>
				{/if}
				<Button variant="outline" class={outline} onclick={() => (confirming = true)}>
					<MapPinOff aria-hidden="true" /> Remove location
				</Button>
			</div>
		{/if}
	</section>
{/if}
