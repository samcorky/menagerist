import { getMapSource, type MapResponse, type MapTilesResponse } from '$lib/api/client';

let asked: Promise<MapResponse | null> | null = null;

/** The map services an administrator chose. Asked once per page load. */
function services(): Promise<MapResponse | null> {
	asked ??= getMapSource().then(
		(result) => {
			if (result.error) asked = null;
			return result.data ?? null;
		},
		() => {
			asked = null;
			return null;
		}
	);
	return asked;
}

/**
 * Where map tiles come from, or null when no maps are shown. The page's security policy,
 * which lets the tiles in, is also fixed at load.
 */
export function mapSource(): Promise<MapTilesResponse | null> {
	return services().then((found) => found?.tiles ?? null);
}

/** Whether places can be looked up by name or address. */
export function addressLookup(): Promise<boolean> {
	return services().then((found) => found?.address_lookup ?? false);
}

/** Whether areas can be looked up by name. */
export function areaLookup(): Promise<boolean> {
	return services().then((found) => found?.area_lookup ?? false);
}

export function forgetMapSource(): void {
	asked = null;
}
