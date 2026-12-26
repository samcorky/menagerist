import { readStored, writeStored } from '$lib/remembered';

// Whether an item's timeline has the dates of the items it is connected to: this person's choice
// for each type of item, on this device. A person's gigs belong there; a film's director's
// birthday does not, and nothing but the person can tell which is which.

const KEY = 'timeline-connected-dates';

function readTypes(): string[] {
	try {
		const found: unknown = JSON.parse(readStored(KEY) ?? '[]');
		return Array.isArray(found) ? found.filter((type) => typeof type === 'string') : [];
	} catch {
		return [];
	}
}

export const hasConnectedDates = (type: string | null | undefined): boolean =>
	readTypes().includes(type ?? '');

export function setConnectedDates(type: string | null | undefined, on: boolean): void {
	const others = readTypes().filter((other) => other !== (type ?? ''));
	writeStored(KEY, JSON.stringify(on ? [...others, type ?? ''] : others));
}
