import type { PlaceResponse } from '$lib/api/client';

// The matches a person chose for places a source only names, by the source's field name.
export type PlaceChoices = Record<string, { from: string; place: PlaceResponse }>;

export function withPlace(
	chosen: PlaceChoices,
	field: string,
	from: string,
	place: PlaceResponse
): PlaceChoices {
	return { ...chosen, [field]: { from, place } };
}

export function withoutPlace(chosen: PlaceChoices, field: string): PlaceChoices {
	return Object.fromEntries(Object.entries(chosen).filter(([name]) => name !== field));
}

/** What a review or an apply is sent. */
export function placesBody(chosen: PlaceChoices): Record<string, PlaceResponse> {
	return Object.fromEntries(Object.entries(chosen).map(([field, { place }]) => [field, place]));
}
