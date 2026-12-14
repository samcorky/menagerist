<script lang="ts">
	import { untrack } from 'svelte';
	import type * as Leaflet from 'leaflet';
	import { Button } from '$lib/components/ui/button/index.js';
	import type { MapTilesResponse } from '$lib/api/client';
	import { baseMap, loadLeaflet } from './map-base';
	import { arrowStep, tidyPoint } from './map-helpers';
	import type { Point } from './maps';

	// A map to draw one area on: each click adds a corner, a corner is dragged or moved with the
	// arrow keys (Shift for small steps), and Delete takes it away. Without a pointer, the map is
	// moved with the arrow keys and a corner added at its middle.
	let {
		tiles,
		corners,
		imported = null,
		start = null,
		onchange,
		onclear
	}: {
		tiles: MapTilesResponse;
		corners: Point[];
		/** An outline shown as it is, in place of corners. */
		imported?: [number, number][][][] | null;
		/** Where to look, when asked to go somewhere. */
		start?: Point | null;
		onchange: (corners: Point[]) => void;
		onclear: () => void;
	} = $props();

	const CLOSE = 14;

	let failed = $state(false);
	let map = $state.raw<Leaflet.Map | null>(null);
	let library: typeof Leaflet | null = null;
	let shapes: Leaflet.FeatureGroup | null = null;
	let pins: Leaflet.Marker[] = [];

	const tidy = (at: Leaflet.LatLng) => tidyPoint({ lat: at.lat, lon: at.lng });
	const add = (at: Leaflet.LatLng) => {
		if (!imported) onchange([...corners, tidy(at)]);
	};
	const moved = (index: number, to: Leaflet.LatLng) =>
		onchange(corners.map((corner, i) => (i === index ? tidy(to) : corner)));

	function onkey(event: KeyboardEvent, index: number) {
		if (!map) return;
		if (event.key === 'Delete' || event.key === 'Backspace') {
			event.preventDefault();
			event.stopPropagation();
			onchange(corners.filter((_, i) => i !== index));
			return;
		}
		const step = arrowStep(event.key, event.shiftKey);
		if (!step) return;
		event.preventDefault();
		event.stopPropagation();
		const at = map.latLngToContainerPoint(pins[index].getLatLng()).add(step);
		moved(index, map.containerPointToLatLng(at));
	}

	function draw(to: readonly Point[], outline: [number, number][][][] | null) {
		if (!map || !library) return;
		const L = library;
		shapes ??= L.featureGroup().addTo(map);
		shapes.clearLayers();
		// The map takes latitude first, a saved outline longitude. Each polygon is drawn
		// on its own, so where two overlap is filled, as it is searched.
		const polygons = outline
			? outline.map((polygon) =>
					polygon.map((ring) => ring.map(([lon, lat]): [number, number] => [lat, lon]))
				)
			: [[to.map((c): [number, number] => [c.lat, c.lon])]];
		for (const rings of polygons) {
			L.polygon(rings, { className: 'place-area', interactive: false }).addTo(shapes);
		}
		while (pins.length > to.length) pins.pop()?.remove();
		to.forEach((corner, index) => {
			const at: [number, number] = [corner.lat, corner.lon];
			if (pins[index]) return void pins[index].setLatLng(at);
			const pin = L.marker(at, {
				draggable: true,
				keyboard: true,
				title: `Corner ${index + 1}: drag it, or use the arrow keys. Delete removes it`,
				icon: L.divIcon({ className: 'area-corner', iconSize: [20, 20], iconAnchor: [10, 10] })
			});
			pin.on('dragend', () => moved(index, pin.getLatLng()));
			pin.addTo(map!);
			pin.getElement()?.addEventListener('keydown', (event) => onkey(event, index));
			pins[index] = pin;
		});
	}

	function show(node: HTMLElement) {
		let gone = false;
		let made: Leaflet.Map | null = null;
		let resized: ResizeObserver | null = null;
		void (async () => {
			const L = await loadLeaflet();
			if (gone) return;
			library = L;
			made = baseMap(
				L,
				node,
				tiles,
				// A double click would add two corners as it zoomed.
				{ center: [30, 0], zoom: 2, doubleClickZoom: false },
				(none) => (failed = none)
			);
			made.on('click', (event) => add(event.latlng));
			resized = new ResizeObserver(() => made?.invalidateSize());
			resized.observe(node);
			map = made;
		})().catch(() => (failed = true));
		return () => {
			gone = true;
			resized?.disconnect();
			made?.remove();
			map = null;
			shapes = null;
			pins = [];
		};
	}

	$effect(() => {
		if (map) draw(corners, imported);
	});

	// An imported outline may be anywhere, so the map goes to it.
	$effect(() => {
		if (map && imported && shapes) map.fitBounds(shapes.getBounds());
	});

	$effect(() => {
		const to = start;
		if (map && to)
			map.setView(
				[to.lat, to.lon],
				Math.min(
					CLOSE,
					untrack(() => tiles.max_zoom)
				)
			);
	});
</script>

<div class="space-y-2">
	<div
		{@attach show}
		class="isolate h-72 w-full min-w-0 overflow-hidden rounded-md border bg-muted"
		role="region"
		aria-label="Map to draw the area on"
		data-testid="area-map"
	></div>
	{#if failed}
		<p class="text-xs text-muted-foreground" role="status">The map pictures could not be loaded.</p>
	{/if}
	<div class="flex flex-wrap items-center gap-2">
		<Button
			type="button"
			variant="outline"
			size="sm"
			class="pointer-coarse:h-11"
			disabled={!map || imported !== null}
			onclick={() => map && add(map.getCenter())}
		>
			Add corner at centre
		</Button>
		<Button
			type="button"
			variant="ghost"
			size="sm"
			class="pointer-coarse:h-11"
			disabled={!corners.length}
			onclick={() => onchange(corners.slice(0, -1))}
		>
			Undo corner
		</Button>
		<Button
			type="button"
			variant="ghost"
			size="sm"
			class="pointer-coarse:h-11"
			disabled={!corners.length && !imported}
			onclick={onclear}
		>
			Clear
		</Button>
	</div>
</div>
