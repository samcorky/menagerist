import { describePlace, lookUpAreas, lookUpPlaces, type PlaceResponse } from '$lib/api/client';

const FAILED = 'The address lookup did not answer. Try again shortly.';

const told = (error: unknown) => (error as { detail?: string } | undefined)?.detail ?? FAILED;

/** The places matching `text`, or why they cannot be had. */
export async function findPlaces(text: string): Promise<PlaceResponse[] | string> {
	try {
		const result = await lookUpPlaces({ body: { text } });
		return result.data ? result.data.places : told(result.error);
	} catch {
		return FAILED;
	}
}

/** The address at a point, null where there is none, or why it cannot be had. */
export async function addressAt(lat: number, lon: number): Promise<PlaceResponse | null | string> {
	try {
		const result = await describePlace({ body: { lat, lon } });
		return result.data ? result.data.place : told(result.error);
	} catch {
		return FAILED;
	}
}

/**
 * The outline round a place picked by name, as JSON; null where there is none to be had. It is
 * extra detail, so failing to get it says nothing.
 */
export async function outlineOf(place: PlaceResponse): Promise<string | null> {
	try {
		const around = { lat: place.lat, lon: place.lon };
		const result = await lookUpAreas({ body: { text: place.label, around } });
		const area = result.data?.areas[0];
		return area ? JSON.stringify(area.outline) : null;
	} catch {
		return null;
	}
}
