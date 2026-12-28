import { describe, expect, it } from 'vitest';
import type { RunSummaryResponse } from '$lib/api/client';
import {
	failureLine,
	fillLine,
	isMoving,
	madeLinks,
	runCounts,
	runPercent,
	runTitle,
	statusWords,
	timeRange,
	waitingToFill
} from '$lib/enrichment-runs';
import { formatDateTime, formatTime } from '$lib/format-date';

const run = (over: Partial<RunSummaryResponse> = {}) =>
	({
		id: 'r1',
		kind: 'link',
		status: 'running',
		total: 120,
		done: 84,
		linked: 61,
		to_review: 14,
		to_fill: 0,
		filled: 0,
		found_nothing: 9,
		found: 0,
		unlinked: 0,
		failed: 0,
		created_at: '2026-12-04T19:00:00Z',
		...over
	}) as RunSummaryResponse;

describe('run words', () => {
	it('names the source once', () => {
		expect(failureLine('Wikidata', 'Wikidata could not be reached.')).toBe(
			'Wikidata could not be reached.'
		);
		expect(failureLine('Wikidata', 'It was busy.')).toBe('Wikidata: It was busy.');
		expect(failureLine('', 'This item is no longer there.')).toBe('This item is no longer there.');
	});

	it('names a run by what it does and how much it covers', () => {
		expect(runTitle(run())).toBe('Linking 120 items');
		expect(runTitle(run({ total: 1 }))).toBe('Linking 1 item');
	});

	it('words an enrich run by what it filled and what it left', () => {
		const enrich = run({
			kind: 'enrich',
			linked: 0,
			filled: 12,
			to_review: 2,
			found_nothing: 1,
			unlinked: 3
		});
		expect(runTitle(enrich)).toBe('Enriching 120 items');
		expect(runCounts(enrich)).toBe(
			'12 enriched · 2 need you · 1 nothing to fill · 3 not linked yet'
		);
		expect(runCounts(run({ kind: 'enrich', linked: 0, to_review: 0, found_nothing: 0 }))).toBe(
			'Nothing yet'
		);
	});

	it('says where it has got to', () => {
		expect(statusWords(run({ status: 'queued' }))).toBe('Waiting its turn');
		expect(statusWords(run())).toBe('Working: 84 of 120');
		expect(statusWords(run({ status: 'paused' }))).toBe('Paused at 84 of 120');
		expect(statusWords(run({ status: 'finished', done: 120 }))).toBe('Finished');
		expect(statusWords(run({ status: 'cancelled' }))).toBe('Cancelled after 84 of 120');
		expect(statusWords(run({ status: 'failed' }))).toBe('Could not finish');
		expect(statusWords(run({ status: 'finished', undone_at: '2026-12-04T20:00:00Z' }))).toBe(
			'Undone'
		);
	});

	it('counts what came of it, leaving out what is nothing', () => {
		expect(runCounts(run())).toBe('61 links made · 14 need you · 9 nothing found');
		expect(runCounts(run({ linked: 1, to_review: 1, found_nothing: 0 }))).toBe(
			'1 link made · 1 needs you'
		);
		expect(runCounts(run({ linked: 0, to_review: 0, found_nothing: 0 }))).toBe('Nothing yet');
		expect(runCounts(run({ linked: 0, to_review: 1, found_nothing: 0, failed: 1 }))).toBe(
			'1 needs you · 1 could not be read'
		);
	});

	it('measures progress and knows when more is coming', () => {
		expect(runPercent(run())).toBe(70);
		expect(runPercent(run({ total: 0, done: 0 }))).toBe(0);
		expect(isMoving(run({ status: 'queued' }))).toBe(true);
		expect(isMoving(run())).toBe(true);
		expect(isMoving(run({ status: 'paused' }))).toBe(false);
	});
});

describe('madeLinks', () => {
	const result = (item_id: string, linked: object[]) => ({
		item_id,
		linked,
		choose: [],
		failed: [],
		needs_review: false
	});

	it('lists each link with its item, source, record and time, in the order worked', () => {
		const links = madeLinks({
			results: [
				result('i1', [
					{
						provider: 'wikidata',
						external_id: 'Q1',
						title: 'Dune',
						made_at: '2026-12-05T12:00:03Z',
						because: 'TMDB and Wikidata agree: IMDb nm1'
					},
					{ provider: 'open_library', external_id: 'OL1', title: 'Dune' }
				]),
				result('i2', []),
				result('i3', [{ provider: 'wikidata', external_id: 'Q3', title: 'Emma', made_at: null }])
			]
		} as unknown as Parameters<typeof madeLinks>[0]);

		expect(links).toEqual([
			{
				key: 'i1:wikidata',
				itemId: 'i1',
				provider: 'wikidata',
				externalId: 'Q1',
				title: 'Dune',
				madeAt: '2026-12-05T12:00:03Z',
				because: 'TMDB and Wikidata agree: IMDb nm1'
			},
			{
				key: 'i1:open_library',
				itemId: 'i1',
				provider: 'open_library',
				externalId: 'OL1',
				title: 'Dune',
				madeAt: null,
				because: ''
			},
			{
				key: 'i3:wikidata',
				itemId: 'i3',
				provider: 'wikidata',
				externalId: 'Q3',
				title: 'Emma',
				madeAt: null,
				because: ''
			}
		]);
	});

	it('has none for a run that linked nothing', () => {
		expect(madeLinks({ results: [] })).toEqual([]);
	});
});

describe('timeRange', () => {
	const started = '2026-12-04T19:00:03Z';

	it('gives the start and, within one day, only the time it ended', () => {
		const ended = '2026-12-04T19:03:30Z';
		expect(timeRange({ started_at: started, finished_at: ended })).toBe(
			`${formatDateTime(started).local} – ${formatTime(ended)}`
		);
	});

	it('gives both ends in full when it went past a day', () => {
		const ended = '2026-12-06T09:00:00Z';
		expect(timeRange({ started_at: started, finished_at: ended })).toBe(
			`${formatDateTime(started).local} – ${formatDateTime(ended).local}`
		);
	});

	it('gives only the start while it is still going, and nothing before a worker took it up', () => {
		expect(timeRange({ started_at: started, finished_at: null })).toBe(
			`From ${formatDateTime(started).local}`
		);
		expect(timeRange({ started_at: null, finished_at: null })).toBeNull();
	});
});

describe('a scan run', () => {
	it('is named for scanning and counts the gaps it found', () => {
		expect(runTitle(run({ kind: 'scan', total: 3 }))).toBe('Scanning 3 items');
		expect(runCounts(run({ linked: 0, to_review: 0, found_nothing: 2, found: 1 }))).toBe(
			'1 gap found · 2 nothing found'
		);
		expect(runCounts(run({ linked: 0, to_review: 0, found_nothing: 0, found: 4 }))).toBe(
			'4 gaps found'
		);
	});
});

describe('a fill run', () => {
	it('names one the scheduled check queued as such', () => {
		expect(runTitle(run({ kind: 'fill', total: 40, scheduled: true }))).toBe(
			'Scheduled check · Filling 40 items'
		);
		expect(runTitle(run({ kind: 'scan', total: 3, scheduled: false }))).toBe('Scanning 3 items');
	});

	it('is named for filling and counts what waits and what was written', () => {
		expect(runTitle(run({ kind: 'fill', total: 3 }))).toBe('Filling 3 items');
		expect(
			runCounts(run({ linked: 0, to_review: 0, found_nothing: 0, to_fill: 2, filled: 1 }))
		).toBe('2 have details to fill in · 1 filled in');
		expect(runCounts(run({ linked: 0, to_review: 0, found_nothing: 0, to_fill: 1 }))).toBe(
			'1 has details to fill in'
		);
	});

	it('lists the items that still have details to write', () => {
		const result = (item_id: string, fill: string[], written: string[]) => ({
			item_id,
			linked: [],
			choose: [],
			failed: [],
			fill: fill.map((key) => ({ key, title: key, value: null })),
			written,
			found: 0,
			differs: [],
			unlinked: false,
			needs_review: false
		});
		const waiting = waitingToFill({
			results: [result('a', ['year'], []), result('b', [], ['year']), result('c', [], [])]
		});

		expect(waiting.map((r) => r.item_id)).toEqual(['a']);
	});
});

describe('fillLine', () => {
	const field = (title: string, value: unknown) => ({ key: title.toLowerCase(), title, value });

	it('names each field by its title with what it would write', () => {
		expect(fillLine([field('Birthplace', 'Leeds'), field('Height', 1.93)])).toBe(
			'Birthplace: Leeds · Height: 1.93'
		);
	});
	it('names three, then says how many more', () => {
		const five = ['A', 'B', 'C', 'D', 'E'].map((t) => field(t, 'x'));
		expect(fillLine(five)).toBe('A: x · B: x · C: x · and 2 more');
	});
	it('cuts a long value short and keeps it on one line', () => {
		const long = field(
			'Biography',
			'An actor and singer\nborn in Baltimore, known for many roles.'
		);
		expect(fillLine([long])).toBe('Biography: An actor and singer born in Baltimore,…');
	});
	it('writes lists and places as the review does, and a bare title for no value', () => {
		expect(fillLine([field('Tags', ['drama', 'cult'])])).toBe('Tags: drama, cult');
		expect(fillLine([field('Born in', { lat: 1, lon: 2, label: 'Leeds' })])).toBe(
			'Born in: Leeds (1, 2)'
		);
		expect(fillLine([field('Year', null)])).toBe('Year');
	});
});
