import { readStored, writeStored } from '$lib/remembered';

export const NAMES = ['zoomed', 'always', 'picked'] as const;

/** How the connections map is drawn: this person's choice on this device, not in the address. */
export interface Display {
	/** Dots in their item type's colour. */
	colour: boolean;
	/** The item type's icon inside its dot. */
	icons: boolean;
	arrows: boolean;
	/** When to name dots: close enough to read, whenever there is room, or only around the one picked. */
	names: (typeof NAMES)[number];
	/** Items joined to nothing else that is shown. */
	alone: boolean;
	/** Dots bigger with more connections. */
	bySize: boolean;
	/** How big dots are, and how far apart; 1 is the middle. */
	size: number;
	spacing: number;
}

export const DISPLAY: Readonly<Display> = {
	colour: true,
	icons: false,
	arrows: false,
	names: 'zoomed',
	alone: true,
	bySize: true,
	size: 1,
	spacing: 1
};

/** The ends of the two sliders. */
export const LEAST = 0.5;
export const MOST = 2;

const KEY = 'connections-map-display';

/** The remembered choices, with the usual one for any that is missing or makes no sense. */
export function parseDisplay(stored: string | null): Display {
	let found: Partial<Record<keyof Display, unknown>> = {};
	try {
		found = Object(JSON.parse(stored ?? '{}'));
	} catch {
		// Not ours to read; the usual choices do.
	}
	const flag = (key: 'colour' | 'icons' | 'arrows' | 'alone' | 'bySize') =>
		typeof found[key] === 'boolean' ? found[key] : DISPLAY[key];
	const scale = (value: unknown) =>
		typeof value === 'number' && value >= LEAST && value <= MOST ? value : 1;
	return {
		colour: flag('colour'),
		icons: flag('icons'),
		arrows: flag('arrows'),
		names: NAMES.find((choice) => choice === found.names) ?? DISPLAY.names,
		alone: flag('alone'),
		bySize: flag('bySize'),
		size: scale(found.size),
		spacing: scale(found.spacing)
	};
}

export const readDisplay = (): Display => parseDisplay(readStored(KEY));
export const writeDisplay = (display: Display): void => writeStored(KEY, JSON.stringify(display));
