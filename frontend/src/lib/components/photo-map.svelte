<script lang="ts">
	import { Package, X } from '@lucide/svelte';
	import type { MapGroupResponse, MapItemResponse, NodeMediaItemResponse } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button/index.js';
	import ClusterMap from '$lib/field-types/location/ClusterMap.svelte';
	import { mapSource } from '$lib/field-types/location/map-source';
	import { around, type Area } from '$lib/field-types/location/map-places';
	import { groupPhotos, type PhotoPlace } from '$lib/photo-map';

	// Where an item's pictures say they were taken, from the positions kept beside them. A
	// picture whose position was taken out is not shown.
	let {
		photos,
		onopen
	}: {
		photos: readonly NodeMediaItemResponse[];
		onopen: (photo: NodeMediaItemResponse) => void;
	} = $props();

	let tiles = $state<Awaited<ReturnType<typeof mapSource>>>();
	void mapSource().then((found) => (tiles = found));

	let view = $state.raw<{ area: Area; columns: number } | null>(null);
	let map = $state<ClusterMap>();
	let picked = $state.raw<MapItemResponse[] | null>(null);
	let fitted = false;

	// The pictures whose file says where they were taken, as the server has recorded.
	const found = $derived<PhotoPlace[]>(
		photos.flatMap((photo) =>
			photo.taken_at
				? [
						{
							id: photo.id,
							name: photo.filename,
							thumbnail: photo.thumbnail_url ?? null,
							lat: photo.taken_at.lat,
							lon: photo.taken_at.lon
						}
					]
				: []
		)
	);

	const groups = $derived(view ? groupPhotos(found, view.area, view.columns) : []);

	// Move to the pictures once they are known.
	$effect(() => {
		if (fitted || found.length === 0 || !map) return;
		const box = around(
			found.map((p) => ({ south: p.lat, north: p.lat, west: p.lon, east: p.lon }))
		);
		if (!box) return;
		fitted = true;
		map.fit(box);
	});

	function open(id: string) {
		const photo = photos.find((p) => p.id === id);
		if (photo) onopen(photo);
	}

	function pick(group: MapGroupResponse) {
		if (group.count === 1) return open(group.items[0].id);
		if (!map?.atClosest()) return map?.fit(group.area);
		picked = group.items;
	}

	const line = $derived(
		found.length === 0
			? 'None of these pictures says where it was taken.'
			: `${found.length} of ${photos.length} ${photos.length === 1 ? 'picture' : 'pictures'} ${found.length === 1 ? 'says where it was' : 'say where they were'} taken`
	);
</script>

{#if tiles}
	<div class="space-y-2" data-testid="photo-map">
		<div class="relative">
			<ClusterMap
				bind:this={map}
				{tiles}
				{groups}
				label="Map of where the pictures were taken"
				onview={(area, columns) => (view = { area, columns })}
				onpick={pick}
				class="h-72 sm:h-96"
			/>
			{#if picked}
				<div
					class="absolute inset-x-2 bottom-2 z-10 mx-auto max-h-[60%] max-w-md overflow-y-auto rounded-lg border bg-background p-2 shadow-lg"
					role="dialog"
					aria-label="Pictures at this place"
				>
					<div class="flex items-center justify-between gap-2 pl-2">
						<span class="text-sm font-medium">Taken here</span>
						<Button
							variant="ghost"
							size="icon-sm"
							class="pointer-coarse:size-11"
							aria-label="Close"
							onclick={() => (picked = null)}
						>
							<X aria-hidden="true" />
						</Button>
					</div>
					<ul>
						{#each picked as item (item.id)}
							<li>
								<button
									type="button"
									class="flex w-full items-center gap-3 rounded-md p-2 text-left hover:bg-muted"
									onclick={() => open(item.id)}
								>
									{#if item.cover_thumbnail_url}
										<img
											src={item.cover_thumbnail_url}
											alt=""
											class="size-12 shrink-0 rounded-md object-cover"
										/>
									{:else}
										<span
											class="flex size-12 shrink-0 items-center justify-center rounded-md bg-muted"
										>
											<Package class="size-5 text-muted-foreground" aria-hidden="true" />
										</span>
									{/if}
									<span class="min-w-0 truncate font-medium">{item.name}</span>
								</button>
							</li>
						{/each}
					</ul>
				</div>
			{/if}
		</div>
		<p class="text-sm text-muted-foreground" role="status">{line}</p>
	</div>
{/if}
