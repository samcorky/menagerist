/** The map a person's "Open in maps" goes to (the `maps.map_app` preference). */
export type MapApp = 'openstreetmap' | 'google' | 'apple' | 'device';

export const MAP_APPS: readonly MapApp[] = ['openstreetmap', 'google', 'apple', 'device'];

export type Point = { lat: number; lon: number };

export function mapApp(preference: unknown): MapApp {
	return MAP_APPS.find((app) => app === preference) ?? 'openstreetmap';
}

/** A link to the point. Nothing is requested until the person follows it. */
export function mapLink({ lat, lon }: Point, app: MapApp, label = ''): string {
	const point = `${lat},${lon}`;
	switch (app) {
		case 'google':
			return `https://www.google.com/maps/search/?api=1&query=${point}`;
		case 'apple':
			return `https://maps.apple.com/?ll=${point}&q=${encodeURIComponent(label || point)}`;
		case 'device':
			return `geo:${point}?q=${point}`;
		default:
			return `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=16/${lat}/${lon}`;
	}
}
