<script lang="ts">
	import { untrack } from 'svelte';
	import type * as Leaflet from 'leaflet';
	import type { AreaDetailResponse, MapGroupResponse, MapTilesResponse } from '$lib/api/client';
	import { baseMap, loadLeaflet, PIN } from './map-base';
	import { columnsFor, lonNear, viewArea, type Area } from './map-places';

	// A map of many places, each marker one group of them. `onview` is told what is in view
	// whenever that changes.
	let {
		tiles,
		groups,
		outlines = [],
		start = null,
		label,
		onview,
		onpick,
		class: className = ''
	}: {
		tiles: MapTilesResponse;
		groups: readonly MapGroupResponse[];
		/** Areas being searched inside, drawn under the markers. */
		outlines?: readonly AreaDetailResponse[];
		/** Where to open; the whole world without it. */
		start?: { lat: number; lon: number; zoom: number } | null;
		label: string;
		onview: (area: Area, columns: number, view: { lat: number; lon: number; zoom: number }) => void;
		onpick: (group: MapGroupResponse) => void;
		class?: string;
	} = $props();

	let failed = $state(false);
	let map = $state.raw<Leaflet.Map | null>(null);
	let library: typeof Leaflet | null = null;
	let markers: Leaflet.LayerGroup | null = null;
	let shapes: Leaflet.LayerGroup | null = null;

	/** Zoom and move so that `area` fills the map. */
	export function fit(area: Area) {
		map?.fitBounds(
			[
				[area.south, area.west],
				[area.north, area.east < area.west ? area.east + 360 : area.east]
			],
			{ padding: [48, 48], maxZoom: Math.min(15, tiles.max_zoom) }
		);
	}

	/** Whether the map can be zoomed no further. */
	export function atClosest(): boolean {
		return map ? map.getZoom() >= map.getMaxZoom() : false;
	}

	function report() {
		if (!map) return;
		const bounds = map.getBounds();
		const size = map.getSize();
		const centre = map.getCenter();
		onview(
			viewArea(bounds.getSouth(), bounds.getWest(), bounds.getNorth(), bounds.getEast()),
			columnsFor(size.x, size.y),
			{ lat: centre.lat, lon: centre.lng, zoom: map.getZoom() }
		);
	}

	function show(node: HTMLElement) {
		let gone = false;
		let made: Leaflet.Map | null = null;
		let resized: ResizeObserver | null = null;
		void (async () => {
			const L = await loadLeaflet();
			if (gone) return;
			library = L;
			const from = untrack(() => start);
			made = baseMap(
				L,
				node,
				tiles,
				{
					center: from ? [from.lat, from.lon] : [30, 0],
					zoom: from?.zoom ?? 2,
					minZoom: 0,
					maxZoom: tiles.max_zoom,
					worldCopyJump: true
				},
				(none) => (failed = none)
			);
			shapes = L.layerGroup().addTo(made);
			markers = L.layerGroup().addTo(made);
			made.on('moveend', report);
			resized = new ResizeObserver(() => made?.invalidateSize());
			resized.observe(node);
			map = made;
			report();
		})().catch(() => (failed = true));
		return () => {
			gone = true;
			resized?.disconnect();
			made?.remove();
			map = null;
			markers = null;
			shapes = null;
		};
	}

	$effect(() => {
		if (!map || !library || !shapes) return;
		shapes.clearLayers();
		const centre = untrack(() => map!.getCenter().lng);
		for (const polygon of outlines.flatMap((area) => area.outline)) {
			// A polygon's rings together, so its holes are left unfilled, as searched.
			const rings = polygon.map((ring) =>
				ring.map(([lon, lat]): [number, number] => [lat, lonNear(lon, centre)])
			);
			library
				.polygon(rings, { className: 'place-area', interactive: false, fillRule: 'evenodd' })
				.addTo(shapes);
		}
	});

	function title(group: MapGroupResponse): string {
		return group.count === 1 && group.items[0] ? group.items[0].name : `${group.count} places`;
	}

	$effect(() => {
		if (!map || !library || !markers) return;
		markers.clearLayers();
		const centre = map.getCenter().lng;
		for (const group of groups) {
			const one = group.count === 1;
			const marker = library.marker([group.lat, lonNear(group.lon, centre)], {
				title: title(group),
				alt: title(group),
				icon: library.divIcon({
					html: one ? PIN : `<span>${group.count > 999 ? '999+' : group.count}</span>`,
					className: one ? 'place-pin' : 'place-count',
					iconSize: [44, 44],
					iconAnchor: one ? [22, 37] : [22, 22]
				})
			});
			marker.on('click', () => onpick(group));
			marker.addTo(markers);
			// The number drawn on a marker would otherwise be its whole name.
			marker.getElement()?.setAttribute('aria-label', title(group));
		}
	});
</script>

<div class="relative {className}">
	<div
		{@attach show}
		class="isolate size-full overflow-hidden rounded-md border bg-muted"
		role="region"
		aria-label={label}
		data-testid="cluster-map"
	></div>
	{#if failed}
		<p class="text-xs text-muted-foreground" role="status">The map pictures could not be loaded.</p>
	{/if}
</div>
