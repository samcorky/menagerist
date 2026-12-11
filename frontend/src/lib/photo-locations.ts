import { getMediaLocation } from '$lib/api/client';

export type Point = { lat: number; lon: number };

// What each picture said, kept for the visit so a map opened twice asks once. A picture's
// position is read from its file each time it is asked for, so this is only a shortcut.
const known = new Map<string, Promise<Point | null>>();

/** Where a picture says it was taken, or null; a failed read is not remembered. */
export function photoPoint(assetId: string): Promise<Point | null> {
	let answer = known.get(assetId);
	if (!answer) {
		answer = getMediaLocation({ path: { asset_id: assetId } }).then(
			(result) => {
				if (result.error) known.delete(assetId);
				return result.data?.location ?? null;
			},
			() => {
				known.delete(assetId);
				return null;
			}
		);
		known.set(assetId, answer);
	}
	return answer;
}

/** Ask again next time, as the position was taken out of the file. */
export function forgetPhotoPoint(assetId: string): void {
	known.delete(assetId);
}
