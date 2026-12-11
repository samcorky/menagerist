<script lang="ts">
	import { Package, X } from '@lucide/svelte';
	import type { MapGroupResponse, MapItemResponse, NodeMediaItemResponse } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button/index.js';
	import { runWithConcurrency } from '$lib/concurrency';
	import ClusterMap from '$lib/field-types/location/ClusterMap.svelte';
	import { mapSource } from '$lib/field-types/location/map-source';
	import { around, type Area } from '$lib/field-types/location/map-places';
	import { photoPoint } from '$lib/photo-locations';
	import { groupPhotos, type PhotoPlace } from '$lib/photo-map';

	// Where an item's pictures say they were taken. Each is read from its file, a few at a time,
	// so nothing is stored and a picture whose position was taken out simply is not shown.
	let {
		photos,
		onopen
	}: {
		photos: readonly NodeMediaItemResponse[];
		onopen: (photo: NodeMediaItemResponse) => void;
	} = $props();

	const READ_AT_ONCE = 4;

	let tiles = $state<Awaited<ReturnType<typeof mapSource>>>();
	void mapSource().then((found) => (tiles = found));

	let found = $state.raw<PhotoPlace[]>([]);
	let reading = $state(true);
	let view = $state.raw<{ area: Area; columns: number } | null>(null);
	let map = $state<ClusterMap>();
	let picked = $state.raw<MapItemResponse[] | null>(null);
	let fitted = false;

	// Read the pictures' positions again when the set of pictures changes.
	$effect(() => {
		const wanted = [...photos];
		let current = true;
		reading = true;
		const placed: PhotoPlace[] = [];
		void runWithConcurrency(wanted, READ_AT_ONCE, async (photo) => {
			const point = await photoPoint(photo.id);
			if (!current || !point) return;
			placed.push({
				id: photo.id,
				name: photo.filename,
				thumbnail: photo.thumbnail_url ?? null,
				...point
			});
		}).then(() => {
			if (!current) return;
			found = placed;
			reading = false;
		});
		return () => {
			current = false;
		};
	});

	const groups = $derived(view ? groupPhotos(found, view.area, view.columns) : []);

	// Move to the pictures once they are known.
	$effect(() => {
		if (reading || fitted || found.length === 0 || !map) return;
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
		reading
			? 'Reading where the pictures were taken…'
			: found.length === 0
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
