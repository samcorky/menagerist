// How the items are laid out, shared by the Items page and a collection's page: a per-device
// choice. Storage can be missing or blocked (private windows, site data off), so every access
// falls back instead of throwing.
export type ViewMode = 'list' | 'grid' | 'map' | 'timeline';

// Not under the `menagerist:` prefix of `remembered.ts`: this key predates it, and changing it
// would reset everyone's choice.
const KEY = 'items-view';

/** The saved layout, or the list when nothing was saved or storage is unavailable. */
export function readViewMode(): ViewMode {
	try {
		const stored = localStorage.getItem(KEY);
		return stored === 'grid' || stored === 'map' || stored === 'timeline' ? stored : 'list';
	} catch {
		return 'list';
	}
}

export function writeViewMode(mode: ViewMode): void {
	try {
		localStorage.setItem(KEY, mode);
	} catch {
		// Not remembering is harmless: the choice applies to this visit.
	}
}
