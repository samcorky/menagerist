import { describe, expect, it } from 'vitest';
import type { EnrichmentProviderResponse, SourceCreditResponse } from '$lib/api/client';
import type { VersionDetailResponse } from '$lib/api/client';
import { buildRows, creditsFor, creditsFromList, productName } from '$lib/about';

const provider = (over: Partial<EnrichmentProviderResponse>): EnrichmentProviderResponse => ({
	key: 'films',
	label: 'Film database',
	needs_api_key: false,
	kinds: [],
	attribution: null,
	website: null,
	pictures_saveable: false,
	...over
});

const owed = (over: Partial<SourceCreditResponse>): SourceCreditResponse => ({
	key: 'films',
	label: 'Film database',
	attribution: 'Data from the film database.',
	website: null,
	turned_off: false,
	...over
});

describe('creditsFromList', () => {
	it('credits each source the server says is owed one, with its words and logo', () => {
		const [credit, other] = creditsFromList([
			owed({ key: 'tmdb', label: 'TMDB', attribution: 'T' }),
			owed({ key: 'films' })
		]);
		expect(credit).toMatchObject({ key: 'tmdb', notice: 'T', turnedOff: false });
		expect(credit.logo).toBeTruthy();
		expect(other.logo).toBeNull();
	});

	it('marks a source that is turned off but still credited for the pictures kept from it', () => {
		const [credit] = creditsFromList([owed({ turned_off: true })]);
		expect(credit.turnedOff).toBe(true);
	});
});

describe('creditsFor', () => {
	it('credits a source that asks for it, with the words it gave', () => {
		const [credit] = creditsFor([provider({ attribution: 'Data from the film database.' })]);
		expect(credit).toEqual({
			key: 'films',
			label: 'Film database',
			notice: 'Data from the film database.',
			logo: null,
			website: null,
			turnedOff: false
		});
	});

	it('carries the address of the source, for its name to link to', () => {
		const [credit] = creditsFor([provider({ attribution: 'A', website: 'https://films.example' })]);
		expect(credit.website).toBe('https://films.example');
	});

	it('gives TMDB its logo, which its terms ask for, and no other source one', () => {
		const credits = creditsFor([
			provider({ key: 'tmdb', label: 'TMDB', attribution: 'T' }),
			provider({ key: 'films', attribution: 'F' })
		]);
		expect(credits[0].logo).toBeTruthy();
		expect(credits[1].logo).toBeNull();
	});

	it.each([
		'open_library',
		'wikidata',
		'musicbrainz',
		'viaf',
		'discogs',
		'tvmaze',
		'igdb',
		'digikey'
	])('picks the logo of %s by its name', (key) => {
		const [credit] = creditsFor([provider({ key, attribution: 'O' })]);
		expect(credit.logo).toBeTruthy();
	});

	it('leaves out a source that asks for no credit, and keeps the order of the rest', () => {
		const credits = creditsFor([
			provider({ key: 'a', attribution: 'A' }),
			provider({ key: 'b' }),
			provider({ key: 'c', attribution: 'C' })
		]);
		expect(credits.map((c) => c.key)).toEqual(['a', 'c']);
	});

	it('has nothing to show when no source is on', () => {
		expect(creditsFor([])).toEqual([]);
	});
});

describe('productName', () => {
	it('gives the package name capitals', () => {
		expect(productName('menagerist')).toBe('Menagerist');
	});

	it('reads a name made of several words, and leaves capitals already there', () => {
		expect(productName('my-collection_manager')).toBe('My Collection Manager');
		expect(productName('MenaGerist')).toBe('MenaGerist');
	});

	it('is empty for an empty name', () => {
		expect(productName('')).toBe('');
	});
});

describe('buildRows', () => {
	const info = (over: Partial<VersionDetailResponse>): VersionDetailResponse => ({
		name: 'menagerist',
		current_version: '1.2.3',
		migration_head: ['abc123'],
		...over
	});

	it('lists what a bug report needs, in order, and leaves out what is unknown', () => {
		const rows = buildRows(info({ branch: 'main', short_sha: 'c75e612', dirty: false }));
		expect(rows.map((r) => r.label)).toEqual(['Branch', 'Commit', 'Migration']);
		expect(rows[1].value).toBe('c75e612');
	});

	it('says when a build has uncommitted changes', () => {
		const rows = buildRows(info({ short_sha: 'c75e612', dirty: true }));
		expect(rows.find((r) => r.label === 'Commit')?.value).toBe('c75e612 (dirty)');
	});

	it('always gives the migration, and says none when there is none', () => {
		expect(buildRows(info({ migration_head: [] }))).toEqual([
			{ label: 'Migration', value: 'none' }
		]);
		expect(buildRows(info({ migration_head: ['a', 'b'] }))[0].value).toBe('a, b');
	});
});
