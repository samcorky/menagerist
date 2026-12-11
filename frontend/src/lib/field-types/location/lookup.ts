import { describePlace, lookUpPlaces, type PlaceResponse } from '$lib/api/client';

const FAILED = 'The address lookup did not answer. Try again shortly.';

const told = (error: unknown) => (error as { detail?: string } | undefined)?.detail ?? FAILED;

/** The places matching `text`, or why they cannot be had. */
export async function findPlaces(text: string): Promise<PlaceResponse[] | string> {
	try {
		const result = await lookUpPlaces({ query: { q: text } });
		return result.data ? result.data.places : told(result.error);
	} catch {
		return FAILED;
	}
}

/** The address at a point, null where there is none, or why it cannot be had. */
export async function addressAt(lat: number, lon: number): Promise<PlaceResponse | null | string> {
	try {
		const result = await describePlace({ query: { lat, lon } });
		return result.data ? result.data.place : told(result.error);
	} catch {
		return FAILED;
	}
}
