import type { Point } from './maps';

/** Leaflet writes the credit as HTML, so what an administrator typed is made plain text. */
export function plainText(text: string): string {
	const entities: Record<string, string> = {
		'&': '&amp;',
		'<': '&lt;',
		'>': '&gt;',
		'"': '&quot;',
		"'": '&#39;'
	};
	return text.replace(/[&<>"']/g, (character) => entities[character]);
}

/** A point as it is stored: six decimal places, and the longitude brought back into range. */
export function tidyPoint({ lat, lon }: Point): Point {
	const round = (value: number) => Math.round(value * 1e6) / 1e6;
	const wrapped = ((((lon + 180) % 360) + 360) % 360) - 180;
	return {
		lat: round(Math.min(90, Math.max(-90, lat))),
		lon: round(lon === 180 ? 180 : wrapped)
	};
}

/** Which way an arrow key moves the pin, in screen pixels; null for any other key. */
export function arrowStep(key: string, fine: boolean): [number, number] | null {
	const by = fine ? 1 : 10;
	switch (key) {
		case 'ArrowUp':
			return [0, -by];
		case 'ArrowDown':
			return [0, by];
		case 'ArrowLeft':
			return [-by, 0];
		case 'ArrowRight':
			return [by, 0];
		default:
			return null;
	}
}
