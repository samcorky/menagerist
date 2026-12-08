import type { Icon } from '@lucide/svelte';
import type { ComponentProps } from 'svelte';

/** One Lucide icon's drawing, as the package keeps it (what `Icon` draws). */
export type IconData = NonNullable<ComponentProps<typeof Icon>['icon']>;

/** The shape the server accepts for an icon name. */
const NAME_SHAPE = /^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/;

export const isIconName = (name: string): boolean => name.length <= 64 && NAME_SHAPE.test(name);

let loading: Promise<Readonly<Record<string, IconData>>> | null = null;

/** Every Lucide icon, fetched once the first time it is asked for. */
export function loadAllIcons(): Promise<Readonly<Record<string, IconData>>> {
	loading ??= import('$lib/lucide-all').then((module) => module.ALL_ICONS);
	// A failed fetch (offline) is tried again next time, not remembered.
	loading.catch(() => (loading = null));
	return loading;
}

/**
 * Set the first time a page needs an icon outside the curated set, so the next start can fetch
 * the full set while idle and the icon is drawn at once, not after the generic one. A person who
 * never uses such an icon never sets it, and pays nothing. Measured at about 90 ms of the generic
 * icon on a normal CPU and 150 to 210 ms on one slowed six times (#885).
 */
export const NEEDS_ALL_ICONS_KEY = 'menagerist.needs-all-icons';

/** Note that this person's types use an icon outside the curated set. */
export function rememberNeedingAllIcons(): void {
	try {
		if (localStorage.getItem(NEEDS_ALL_ICONS_KEY) !== '1') {
			localStorage.setItem(NEEDS_ALL_ICONS_KEY, '1');
		}
	} catch {
		// Storage can be blocked or full; the icon then arrives as it always did.
	}
}

const whenIdle = (run: () => void): void => {
	if (typeof requestIdleCallback === 'function') requestIdleCallback(run);
	else setTimeout(run, 1500);
};

/**
 * At app start, fetch the full icon set in a quiet moment, but only for a person who has needed
 * it before. `idle` and `load` are the browser's idle callback and the loader, for testing.
 */
export function prefetchAllIcons(
	idle: (run: () => void) => void = whenIdle,
	load: () => Promise<unknown> = loadAllIcons
): void {
	try {
		if (localStorage.getItem(NEEDS_ALL_ICONS_KEY) !== '1') return;
	} catch {
		return;
	}
	idle(() => void load().catch(() => {}));
}

/** Most icons the picker adds below the curated ones. */
export const MAX_MORE_ICONS = 120;

/**
 * Icons from the whole set, by name only (the package has no search words): every word typed
 * starts a word of the name. `skip` leaves out the icons already listed.
 */
export function searchAllIcons(
	all: Readonly<Record<string, IconData>>,
	query: string,
	skip: (name: string) => boolean
): string[] {
	const tokens = query.toLowerCase().split(/\s+/).filter(Boolean);
	if (tokens.length === 0) return [];
	const found: string[] = [];
	for (const name of Object.keys(all).sort()) {
		if (skip(name)) continue;
		const words = name.split('-');
		if (tokens.every((token) => words.some((word) => word.startsWith(token)))) found.push(name);
		if (found.length === MAX_MORE_ICONS) break;
	}
	return found;
}
