// The corners of an area being drawn by hand, and the outline they make.
import type { Point } from './maps';

export const MIN_CORNERS = 3;

/** One polygon of one ring of [longitude, latitude] corners ending where it began, or null. */
export function outlineOf(corners: readonly Point[]): [number, number][][][] | null {
	if (corners.length < MIN_CORNERS) return null;
	const ring = corners.map(({ lat, lon }): [number, number] => [lon, lat]);
	return [[[...ring, ring[0]]]];
}
