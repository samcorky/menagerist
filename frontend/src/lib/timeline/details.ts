import { readStored, writeStored } from '$lib/remembered';
import { kindKey, type ConnectionKind } from './words';

// Which connections a timeline says under its events. On an item's page it is every kind but
// those unticked, remembered for each type of item on this device: that item's page is about
// it, so what its signatures were made at belongs there, and a kind another item has, or one
// added later, is shown until it is unticked too. Elsewhere it is only the kinds ticked.

/** `every` but `kinds`, or only `kinds`. */
export interface Shown {
	every: boolean;
	kinds: ConnectionKind[];
}

export const NONE_SHOWN: Shown = { every: false, kinds: [] };

export const isShown = (shown: Shown, kind: ConnectionKind): boolean =>
	shown.every !== shown.kinds.some((other) => kindKey(other) === kindKey(kind));

/** With one kind ticked or unticked. */
export function toggled(shown: Shown, kind: ConnectionKind, on: boolean): Shown {
	const others = shown.kinds.filter((other) => kindKey(other) !== kindKey(kind));
	return { ...shown, kinds: on === shown.every ? others : [...others, kind] };
}

/** As the server takes it. */
export const connectionParams = ({ every, kinds }: Shown) =>
	every ? { connections: 'every' as const, without_connections: kinds } : { connections: kinds };

const KEY = 'timeline-details-hidden';

const isKind = (kind: unknown): kind is ConnectionKind =>
	typeof kind === 'object' &&
	kind !== null &&
	typeof (kind as ConnectionKind).type === 'string' &&
	typeof (kind as ConnectionKind).outgoing === 'boolean';

function readAll(): Record<string, ConnectionKind[]> {
	try {
		const found: unknown = JSON.parse(readStored(KEY) ?? '{}');
		if (typeof found !== 'object' || found === null || Array.isArray(found)) return {};
		return Object.fromEntries(
			Object.entries(found).flatMap(([type, kinds]) =>
				Array.isArray(kinds) ? [[type, kinds.filter(isKind)]] : []
			)
		);
	} catch {
		return {};
	}
}

/** What an item of this type says under its events. */
export const shownFor = (type: string | null | undefined): Shown => ({
	every: true,
	kinds: readAll()[type ?? ''] ?? []
});

export function setShownFor(type: string | null | undefined, { kinds }: Shown): void {
	const { [type ?? '']: _, ...others } = readAll();
	writeStored(KEY, JSON.stringify(kinds.length ? { ...others, [type ?? '']: kinds } : others));
}
