import { describe, expect, it } from 'vitest';
import type { EnrichmentProviderResponse, SourceRecordResponse } from '$lib/api/client';
import { offersFrom, refOf, sourceLabel } from '$lib/source-pictures';

const providers = [
	{ key: 'tmdb', label: 'TMDB', pictures_saveable: true },
	{ key: 'locked', label: 'Locked', pictures_saveable: false }
] as EnrichmentProviderResponse[];

const view = (
	provider: string,
	image: string | null,
	pictures: { provider: string; image_url: string }[] = []
) =>
	({
		provider,
		provider_label: provider.toUpperCase(),
		record: {
			image_url: image,
			url: `https://example.org/${provider}`,
			title: 'Back to the Future'
		},
		pictures: pictures.map((p) => ({ ...p, provider_label: p.provider.toUpperCase(), url: null }))
	}) as unknown as SourceRecordResponse;

const url = (provider: string, ref: string) =>
	`/api/v1/enrichment/sources/${provider}/images/${ref}`;

describe('refOf', () => {
	it("is the source's reference to the picture, the last part of its address", () => {
		expect(refOf(url('tmdb', 'abc123.jpg'))).toBe('abc123.jpg');
		expect(refOf(url('open_library', '9705237'))).toBe('9705237');
		expect(refOf('/api/v1/enrichment/sources/tmdb/images/a%20b.jpg')).toBe('a b.jpg');
	});

	it('is null for an address that is not a source picture', () => {
		expect(refOf('/somewhere/else.jpg')).toBeNull();
		expect(refOf('')).toBeNull();
	});
});

describe('offersFrom', () => {
	it("lists each linked record's picture and the same thing's pictures at other sources", () => {
		const offers = offersFrom(
			[
				view('tmdb', url('tmdb', 'poster.jpg'), [
					{ provider: 'locked', image_url: url('locked', 'x') }
				])
			],
			providers,
			[]
		);
		expect(offers.map((o) => [o.provider, o.ref, o.restricted])).toEqual([
			['tmdb', 'poster.jpg', false],
			['locked', 'x', true]
		]);
		expect(offers[0].label).toBe('TMDB');
	});

	it('lists a picture once, however many records name it, and skips a record with none', () => {
		const offers = offersFrom(
			[
				view('tmdb', url('tmdb', 'poster.jpg')),
				view('tmdb', url('tmdb', 'poster.jpg')),
				view('tmdb', null)
			],
			providers,
			[]
		);
		expect(offers).toHaveLength(1);
	});

	it('marks a picture already kept, so it is not saved twice', () => {
		const [offer] = offersFrom([view('tmdb', url('tmdb', 'poster.jpg'))], providers, [
			{ source_provider: 'tmdb', source_ref: 'poster.jpg' },
			{ source_provider: null, source_ref: null }
		]);
		expect(offer.saved).toBe(true);
	});

	it('warns before keeping from a source not known to let its pictures be saved', () => {
		const [offer] = offersFrom([view('gone', url('gone', 'p.jpg'))], providers, []);
		expect(offer.restricted).toBe(true);
	});
});

describe('sourceLabel', () => {
	it("is the source's name, or its key in capitals when the source is not known", () => {
		expect(sourceLabel(providers, 'tmdb')).toBe('TMDB');
		expect(sourceLabel(providers, 'open_library')).toBe('Open library');
	});
});
