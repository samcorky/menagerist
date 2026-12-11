// What every map here shares: the library, the tiles and how it moves.
import { untrack } from 'svelte';
import type * as Leaflet from 'leaflet';
import { preferences } from '$lib/preferences.svelte';
import type { MapTilesResponse } from '$lib/api/client';
import { plainText } from './map-helpers';

export const PIN =
	'<svg viewBox="0 0 24 24" width="36" height="36" aria-hidden="true">' +
	'<path d="M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0" fill="currentColor" stroke="white" stroke-width="1.5"/>' +
	'<circle cx="12" cy="10" r="3" fill="white"/></svg>';

/** The map library, loaded only when a map is shown. */
export async function loadLeaflet(): Promise<typeof Leaflet> {
	const [{ default: L }] = await Promise.all([
		import('leaflet'),
		import('leaflet/dist/leaflet.css'),
		import('./map.css')
	]);
	return L;
}

/**
 * A map with the tiles, their credit and a scale. `onfail` is told whether no picture at all
 * could be loaded.
 */
export function baseMap(
	L: typeof Leaflet,
	node: HTMLElement,
	tiles: MapTilesResponse,
	options: Leaflet.MapOptions,
	onfail: (failed: boolean) => void
): Leaflet.Map {
	const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
	const map = L.map(node, {
		zoomAnimation: !still,
		fadeAnimation: !still,
		markerZoomAnimation: !still,
		inertia: !still,
		...options
	});
	map.attributionControl.setPrefix(false);
	let drawn = 0;
	L.tileLayer(tiles.url, { maxZoom: tiles.max_zoom, attribution: plainText(tiles.attribution) })
		.on('tileload', () => {
			drawn += 1;
			onfail(false);
		})
		.on('tileerror', () => onfail(drawn === 0))
		.addTo(map);
	const miles = untrack(() => preferences.value('maps.distance_units')) === 'miles';
	L.control.scale({ metric: !miles, imperial: miles }).addTo(map);
	return map;
}
