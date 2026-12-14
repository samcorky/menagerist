import { describe, expect, it } from 'vitest';
import { reviewFor, sameRecords } from '../src/lib/find-at-sources';

const link = { external_id: 'x', kind: 'person', fetched_at: '', applied_at: null };
const source = (provider: string, linked = false) => ({
	provider,
	provider_label: provider,
	kind: 'person',
	kind_label: 'People',
	link: linked ? link : null,
	attribution: null,
	website: null,
	gave: [],
	gave_keys: [],
	notice: null,
	search_hint: null
});
const record = (external_id: string) => ({ external_id, title: external_id });
const group = (provider: string, ids: string[], failure: string | null = null) => ({
	provider,
	records: ids.map(record),
	failure
});

describe('sameRecords', () => {
	it('keeps the one record a source without a link is known to hold', () => {
		const groups = [group('a', ['1']), group('b', ['2'])];
		expect(sameRecords(groups, [source('a', true), source('b')])).toEqual({ b: record('2') });
	});

	it('leaves out a source that failed or gave more than one', () => {
		const groups = [group('a', ['1', '2']), group('b', ['3'], 'down')];
		expect(sameRecords(groups, [source('a'), source('b')])).toEqual({});
	});
});

describe('reviewFor', () => {
	it('has nothing to fill in from until a source is linked', () => {
		expect(reviewFor([source('a'), source('b')])).toBeNull();
	});

	it('reviews the one linked source on its own', () => {
		expect(reviewFor([source('a'), source('b', true)])).toEqual({ source: source('b', true) });
	});

	it('reviews several linked sources side by side', () => {
		expect(reviewFor([source('a', true), source('b', true)])).toBe('combined');
	});
});
