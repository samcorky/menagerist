import { describe, expect, it } from 'vitest';
import type { ItemSourceResponse, SourceRecordResponse } from '$lib/api/client';
import { linkedSources, pictureOf } from '$lib/source-picture';

const source = (provider: string, linked: boolean) =>
	({
		provider,
		provider_label: provider.toUpperCase(),
		kind: 'movie',
		link: linked ? { external_id: '105', kind: 'movie' } : null
	}) as unknown as ItemSourceResponse;

const view = (
	image: string | null,
	pictures: { image_url: string; provider_label: string; url: string | null }[] = []
) =>
	({
		provider: 'tmdb',
		provider_label: 'TMDB',
		kind: 'movie',
		record: {
			external_id: '105',
			title: 'Back to the Future',
			image_url: image,
			url: 'https://x/105'
		},
		pictures
	}) as unknown as SourceRecordResponse;

describe('linkedSources', () => {
	it('keeps only the sources the item is matched to, in their order', () => {
		const found = linkedSources([source('a', false), source('b', true), source('c', true)]);
		expect(found.map((s) => s.provider)).toEqual(['b', 'c']);
	});

	it('is empty for an item matched to nothing', () => {
		expect(linkedSources([source('a', false)])).toEqual([]);
	});
});

describe('pictureOf', () => {
	it("is the record's own picture, credited to its source, with its page", () => {
		expect(pictureOf(view('/img/a'))).toEqual({
			src: '/img/a',
			credit: 'TMDB',
			href: 'https://x/105'
		});
	});

	it("falls back to the same thing's picture at another source", () => {
		const other = [{ image_url: '/img/b', provider_label: 'Wikidata', url: 'https://w/Q1' }];
		expect(pictureOf(view(null, other))).toEqual({
			src: '/img/b',
			credit: 'Wikidata',
			href: 'https://w/Q1'
		});
	});

	it('is none when the source has no picture', () => {
		expect(pictureOf(view(null))).toBeNull();
	});
});
