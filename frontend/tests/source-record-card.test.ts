// Server-renders SourceRecordCard: the title and source, the detail lines, the picture box, the
// link to the record at its source, and the action passed in.
import { describe, expect, it, vi } from 'vitest';
import { createRawSnippet, type ComponentProps } from 'svelte';
import { render } from 'svelte/server';
import type { CandidateResponse } from '$lib/api/client';

vi.mock('@lucide/svelte', async () => ({
	ExternalLink: (await import('./mocks/noop.svelte')).default,
	ArrowRight: (await import('./mocks/noop.svelte')).default
}));

import SourceRecordCard from '$lib/components/source-record-card.svelte';

const candidate = (over: Partial<CandidateResponse> = {}): CandidateResponse => ({
	external_id: '105',
	title: 'Back to the Future',
	details: ['1985', 'Marty McFly is sent back in time.'],
	image_url: null,
	url: 'https://www.themoviedb.org/movie/105',
	...over
});

const action = createRawSnippet<[{ describedby: string }]>((props) => ({
	render: () => `<button aria-describedby="${props().describedby}">Link</button>`
}));

function html(props: Partial<ComponentProps<typeof SourceRecordCard>> = {}): string {
	return render(SourceRecordCard, {
		props: { candidate: candidate(), source: 'TMDB', ...props }
	}).body;
}

describe('SourceRecordCard', () => {
	it('shows the title, the source it comes from and each detail line', () => {
		const out = html();
		expect(out).toContain('Back to the Future');
		expect(out).toMatch(/TMDB/);
		expect(out).toContain('1985');
		expect(out).toContain('Marty McFly is sent back in time.');
	});

	it("makes the title a link to the record's own page when given one", () => {
		const out = html({ href: '/sources/tmdb/movie/105' });
		expect(out).toMatch(
			/<a [^>]*href="\/sources\/tmdb\/movie\/105"[^>]*>\s*Back to the Future\s*<\/a>/
		);
		expect(html()).not.toContain('href="/sources/');
	});

	it('says when you have another edition, linking to that item', () => {
		const out = html({ editionHref: '/items/abc' });
		expect(out).toMatch(
			/<a [^>]*href="\/items\/abc"[^>]*>\s*You have another edition[\s\S]*?<\/a>/
		);
		expect(html()).not.toContain('another edition');
	});

	it('says how many other items are already matched to the record, and nothing when none are', () => {
		expect(html({ alsoMatched: 1 })).toContain('Also matched to 1 other item');
		expect(html({ alsoMatched: 3 })).toContain('Also matched to 3 other items');
		expect(html({ alsoMatched: 0 })).not.toContain('Also matched');
		expect(html()).not.toContain('Also matched');
	});

	it('says which other sources back the record, and nothing when none do', () => {
		expect(html({ agrees: 'Wikidata agrees: IMDb nm0000005' })).toContain(
			'Wikidata agrees: IMDb nm0000005'
		);
		expect(html()).not.toContain('data-testid="agrees"');
	});

	it('runs short details together on one line, so the card stays short', () => {
		const out = html({
			candidate: candidate({ details: ['1985', '116 minutes', 'Robert Zemeckis'] })
		});
		expect(out).toContain('1985 · 116 minutes · Robert Zemeckis');
	});

	it('makes the source name the link to the record, in a new tab, named for both', () => {
		const out = html();
		expect(out).toMatch(/<a [^>]*>\s*TMDB\s*(?:<!---->)?\s*<\/a>/);
		expect(out).toContain('href="https://www.themoviedb.org/movie/105"');
		expect(out).toContain('target="_blank"');
		expect(out).toContain('rel="noopener noreferrer"');
		expect(out).toContain('aria-label="Open Back to the Future at TMDB, in a new tab"');
	});

	it('shows the source name as plain text when the source gave no address', () => {
		const out = html({ candidate: candidate({ url: null }) });
		expect(out).toContain('TMDB');
		expect(out).not.toContain('<a ');
		expect(out).not.toContain('Open Back to the Future');
	});

	it('draws the action it is given, described by the lines', () => {
		const out = html({ action });
		const lines = /id="([^"]+-lines)"/.exec(out)?.[1];
		expect(lines).toBeTruthy();
		expect(out).toContain(`<button aria-describedby="${lines}">Link</button>`);
	});

	it('draws no action when none is given', () => {
		expect(html()).not.toContain('<button');
	});

	it('keeps room for a picture only when asked, and draws the one it has', () => {
		expect(html()).not.toContain('<img');
		expect(html({ withPictures: true })).not.toContain('<img');
		const out = html({
			withPictures: true,
			candidate: candidate({ image_url: '/api/v1/enrichment/sources/tmdb/images/a.jpg' })
		});
		expect(out).toContain('src="/api/v1/enrichment/sources/tmdb/images/a.jpg"');
		expect(out).toContain('alt=""');
	});

	it('lets a long title wrap instead of cutting it short', () => {
		const out = html({
			candidate: candidate({ title: 'Star Trek: The Next Generation Collection' })
		});
		expect(out).toContain('break-words');
		expect(out).not.toContain('truncate');
	});
});
