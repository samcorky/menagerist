import { describe, expect, it } from 'vitest';
import { itemPreviewFor, rememberItemPreview } from '$lib/item-preview';

const item = { id: 'a', name: 'Alien', cover_thumbnail_url: '/api/v1/media/m/thumbnail' };

describe('item preview', () => {
	it('hands back the item that was clicked, for that item only', () => {
		rememberItemPreview(item);
		expect(itemPreviewFor('a')).toEqual({
			id: 'a',
			name: 'Alien',
			cover_thumbnail_url: '/api/v1/media/m/thumbnail',
			source_picture: null
		});
		expect(itemPreviewFor('b')).toBeNull();
	});

	it('keeps only the latest click', () => {
		rememberItemPreview(item);
		rememberItemPreview({ id: 'c', name: 'Aliens' });
		expect(itemPreviewFor('a')).toBeNull();
		expect(itemPreviewFor('c')).toEqual({
			id: 'c',
			name: 'Aliens',
			cover_thumbnail_url: null,
			source_picture: null
		});
	});

	it('keeps the picture a source offered, so the page can open with it', () => {
		const picture = {
			provider: 'tmdb',
			ref: 'p.jpg',
			url: '/api/v1/enrichment/providers/tmdb/images/p.jpg'
		};
		rememberItemPreview({ id: 'd', name: 'Arnold', source_picture: picture });
		expect(itemPreviewFor('d')?.source_picture).toEqual({
			provider: 'tmdb',
			url: '/api/v1/enrichment/providers/tmdb/images/p.jpg'
		});
	});
});
