import { getMapSource, type MapTilesResponse } from '$lib/api/client';

let asked: Promise<MapTilesResponse | null> | null = null;

/**
 * Where map tiles come from, or null when no maps are shown. Asked once per page load: the
 * page's security policy, which lets the tiles in, is also fixed at load.
 */
export function mapSource(): Promise<MapTilesResponse | null> {
	asked ??= getMapSource().then(
		(result) => {
			if (result.error) asked = null;
			return result.data?.tiles ?? null;
		},
		() => {
			asked = null;
			return null;
		}
	);
	return asked;
}

export function forgetMapSource(): void {
	asked = null;
}
