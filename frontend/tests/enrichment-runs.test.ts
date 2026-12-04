import { describe, expect, it } from 'vitest';
import type { RunSummaryResponse } from '$lib/api/client';
import {
	failureLine,
	isMoving,
	runCounts,
	runPercent,
	runTitle,
	statusWords
} from '$lib/enrichment-runs';

const run = (over: Partial<RunSummaryResponse> = {}) =>
	({
		id: 'r1',
		kind: 'link',
		status: 'running',
		total: 120,
		done: 84,
		linked: 61,
		to_review: 14,
		found_nothing: 9,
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
	});

	it('measures progress and knows when more is coming', () => {
		expect(runPercent(run())).toBe(70);
		expect(runPercent(run({ total: 0, done: 0 }))).toBe(0);
		expect(isMoving(run({ status: 'queued' }))).toBe(true);
		expect(isMoving(run())).toBe(true);
		expect(isMoving(run({ status: 'paused' }))).toBe(false);
	});
});
