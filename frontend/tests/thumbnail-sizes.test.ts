import { describe, expect, it } from 'vitest';
import { largestThumbnail, thumbnailSrcset } from '$lib/thumbnail-sizes';

const base = '/api/v1/media/a/thumbnail';
const photo = {
	thumbnail_url: base,
	thumbnail_width: 320,
	thumbnail_sizes: [
		{ width: 640, height: 480, url: `${base}?size=640` },
		{ width: 1280, height: 960, url: `${base}?size=1280` }
	]
};

describe('thumbnailSrcset', () => {
	it('lists the small thumbnail and each larger one by width', () => {
		expect(thumbnailSrcset(photo)).toBe(
			`${base} 320w, ${base}?size=640 640w, ${base}?size=1280 1280w`
		);
	});

	it('gives nothing for a picture with only the small thumbnail', () => {
		expect(thumbnailSrcset({ ...photo, thumbnail_sizes: [] })).toBeUndefined();
	});

	it('gives nothing without a thumbnail, or without knowing its width', () => {
		expect(thumbnailSrcset({ ...photo, thumbnail_url: null })).toBeUndefined();
		expect(thumbnailSrcset({ ...photo, thumbnail_width: null })).toBeUndefined();
	});
});

describe('largestThumbnail', () => {
	it('is the biggest one offered, or the small one when that is all there is', () => {
		expect(largestThumbnail(photo)).toBe(`${base}?size=1280`);
		expect(largestThumbnail({ ...photo, thumbnail_sizes: [] })).toBe(base);
		expect(largestThumbnail({ ...photo, thumbnail_url: null, thumbnail_sizes: [] })).toBe(
			undefined
		);
	});
});
