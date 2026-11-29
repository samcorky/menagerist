// Every Lucide icon's drawing, in one chunk. Only `all-icons.ts` imports this, and only
// dynamically, so the first load never carries it: it is fetched when someone searches the icon
// picker, or when a type uses an icon outside the curated set.
import type { IconData } from '$lib/all-icons';

const modules = import.meta.glob<IconData>('/node_modules/@lucide/svelte/dist/icons/*.svelte', {
	eager: true,
	import: '__iconData'
});

/** Icon drawings by name (`film`, `arrow-up-right`). */
export const ALL_ICONS: Readonly<Record<string, IconData>> = Object.fromEntries(
	Object.entries(modules).map(([path, data]) => [
		path.slice(path.lastIndexOf('/') + 1, -'.svelte'.length),
		data
	])
);
