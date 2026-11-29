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
