import type { MediaAssetResponse } from '$lib/api/client';

/** What a picture offers the browser to choose from: its thumbnails of different sizes. */
type Offer = Pick<MediaAssetResponse, 'thumbnail_url' | 'thumbnail_width' | 'thumbnail_sizes'>;

/**
 * A `srcset` over a picture's thumbnails, small to large, so each screen fetches the smallest
 * that still looks sharp. Nothing for a picture with only the small one, or an older one whose
 * thumbnails have not been regenerated: it keeps its single `src`.
 */
export function thumbnailSrcset(asset: Offer): string | undefined {
	if (!asset.thumbnail_url || !asset.thumbnail_width || asset.thumbnail_sizes.length === 0) {
		return undefined;
	}
	return [
		`${asset.thumbnail_url} ${asset.thumbnail_width}w`,
		...asset.thumbnail_sizes.map((size) => `${size.url} ${size.width}w`)
	].join(', ');
}

/** The largest thumbnail's address: what to show where `srcset` is not understood. */
export function largestThumbnail(asset: Offer): string | undefined {
	return asset.thumbnail_sizes.at(-1)?.url ?? asset.thumbnail_url ?? undefined;
}

/** How wide a cover is on the page, for the browser to choose from `srcset` before layout. */
export const COVER_SIZES = '(min-width: 1024px) 34rem, 100vw';

/** How wide a tile in the gallery's grid is. */
export const TILE_SIZES = '10rem';
