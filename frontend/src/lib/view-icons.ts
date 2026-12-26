import { CalendarDays, MapPinned, Waypoints } from '@lucide/svelte';
import type { ViewKind } from '$lib/saved-views';

/** The icon of each page of Explore, and of the views saved from it. */
export const VIEW_KIND_ICONS = {
	map: MapPinned,
	connections: Waypoints,
	timeline: CalendarDays
} as const satisfies Record<ViewKind, unknown>;
