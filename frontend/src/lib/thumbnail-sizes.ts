import type { MediaAssetResponse, NodeResponse } from '$lib/api/client';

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

/** The longest side of the small thumbnail every photo has, which the larger ones are scaled from. */
const SMALL_THUMBNAIL = 320;

/**
 * A `srcset` for the cover a list, search or card already returned: its small thumbnail and the
 * larger ones. A list response does not carry the small one's width, but its shape follows from
 * any larger size (scaled from the same picture), so it is worked out the way the server does.
 */
export function coverSrcset(
	item: Pick<NodeResponse, 'cover_thumbnail_url' | 'cover_thumbnail_sizes'> | undefined
): string | undefined {
	const first = item?.cover_thumbnail_sizes[0];
	if (!item?.cover_thumbnail_url || !first) return undefined;
	const width = Math.round((first.width * SMALL_THUMBNAIL) / Math.max(first.width, first.height));
	return [
		`${item.cover_thumbnail_url} ${width}w`,
		...item.cover_thumbnail_sizes.map((size) => `${size.url} ${size.width}w`)
	].join(', ');
}

/** How wide a cover is on the page, for the browser to choose from `srcset` before layout. */
export const COVER_SIZES = '(min-width: 1024px) 34rem, 100vw';

/** How wide a tile in the gallery's grid is. */
export const TILE_SIZES = '10rem';

/** How wide a tile in the Items grid is: columns of at least 11rem, a little wider as they fill. */
export const GRID_TILE_SIZES = '12rem';

/** How wide a connection card is on an item's page: 9rem or more, a phone's row is 9rem. */
export const CONNECTION_CARD_SIZES = '10rem';
