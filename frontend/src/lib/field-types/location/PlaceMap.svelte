<script lang="ts">
	import { untrack } from 'svelte';
	import type * as Leaflet from 'leaflet';
	import type { MapTilesResponse } from '$lib/api/client';
	import { baseMap, loadLeaflet, PIN } from './map-base';
	import { arrowStep, tidyPoint } from './map-helpers';
	import type { Point } from './maps';

	// A map of one place. With `onmove` the pin can be put and moved: by clicking, dragging,
	// or with the arrow keys while it has focus (Shift for small steps). The library is loaded
	// only when a map is shown.
	let {
		tiles,
		point,
		label,
		onmove
	}: {
		tiles: MapTilesResponse;
		point: Point | null;
		label: string;
		onmove?: (point: Point) => void;
	} = $props();

	// Close enough to place it, without a tile giving away the very spot.
	const ZOOM = 15;

	let failed = $state(false);
	let map = $state.raw<Leaflet.Map | null>(null);
	let library: typeof Leaflet | null = null;
	let marker: Leaflet.Marker | null = null;
	// Where the person last put the pin on this map, which needs no zooming to.
	let putHere: Point | null = null;

	function move(to: Leaflet.LatLng) {
		putHere = tidyPoint({ lat: to.lat, lon: to.lng });
		onmove?.(putHere);
	}

	function onPinKey(event: KeyboardEvent) {
		const step = arrowStep(event.key, event.shiftKey);
		if (!step || !map || !marker || !onmove) return;
		event.preventDefault();
		event.stopPropagation();
		const at = map.latLngToContainerPoint(marker.getLatLng()).add(step);
		const to = map.containerPointToLatLng(at);
		marker.setLatLng(to);
		map.panInside(to, { padding: [40, 40] });
		move(to);
	}

	function place(to: Point | null) {
		if (!map || !library) return;
		if (!to) {
			marker?.remove();
			marker = null;
			return;
		}
		if (!marker) {
			marker = library.marker([to.lat, to.lon], {
				draggable: Boolean(onmove),
				keyboard: Boolean(onmove),
				title: onmove ? 'Pin: drag it, or use the arrow keys' : label,
				icon: library.divIcon({
					html: PIN,
					className: 'place-pin',
					iconSize: [36, 36],
					iconAnchor: [18, 33]
				})
			});
			marker.on('dragend', () => marker && move(marker.getLatLng()));
			marker.addTo(map);
			marker.getElement()?.addEventListener('keydown', onPinKey);
		} else {
			marker.setLatLng([to.lat, to.lon]);
		}
	}

	function show(node: HTMLElement) {
		let gone = false;
		let made: Leaflet.Map | null = null;
		let resized: ResizeObserver | null = null;
		void (async () => {
			const L = await loadLeaflet();
			if (gone) return;
			library = L;
			const start = untrack(() => point);
			made = baseMap(
				L,
				node,
				tiles,
				{
					center: start ? [start.lat, start.lon] : [30, 0],
					zoom: start ? Math.min(ZOOM, tiles.max_zoom) : 1,
					// A page scroll that passes over the map must not zoom it.
					scrollWheelZoom: false
				},
				(none) => (failed = none)
			);
			made.on('click', (event) => {
				if (!onmove) return;
				place({ lat: event.latlng.lat, lon: event.latlng.lng });
				move(event.latlng);
			});
			resized = new ResizeObserver(() => made?.invalidateSize());
			resized.observe(node);
			map = made;
		})().catch(() => (failed = true));
		return () => {
			gone = true;
			resized?.disconnect();
			made?.remove();
			map = null;
			marker = null;
		};
	}

	// Follow the point as it is typed, found or dragged.
	$effect(() => {
		if (!map) return;
		const to = point;
		place(to);
		if (!to) return;
		const close = Math.min(ZOOM, tiles.max_zoom);
		const pinnedHere =
			putHere && Math.abs(putHere.lat - to.lat) < 1e-5 && Math.abs(putHere.lon - to.lon) < 1e-5;
		// A place typed, searched for or found is gone to, close enough to see it.
		if (!pinnedHere && (map.getZoom() < close || !map.getBounds().contains([to.lat, to.lon]))) {
			map.setView([to.lat, to.lon], Math.max(map.getZoom(), close));
		}
	});
</script>

<div class="space-y-1">
	<div
		{@attach show}
		class="isolate h-56 w-full min-w-0 overflow-hidden rounded-md border bg-muted"
		role="region"
		aria-label={label}
		data-testid="place-map"
	></div>
	{#if failed}
		<p class="text-xs text-muted-foreground" role="status">The map pictures could not be loaded.</p>
	{/if}
</div>
