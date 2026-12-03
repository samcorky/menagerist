import { describe, expect, it } from 'vitest';
import type { RelatedGroupResponse } from '$lib/api/client';
import {
	chosenFilter,
	editionOf,
	filterCounts,
	haveLine,
	recordQuery,
	shownGroups
} from '$lib/source-record-view';

const record = (id: string, items: string[] = [], editions: string[] = []) => ({
	external_id: id,
	title: id,
	details: [],
	image_url: null,
	url: null,
	item_ids: items,
	edition_item_ids: editions
});

const group = (key: string, records: ReturnType<typeof record>[]): RelatedGroupResponse => ({
	key,
	label: key,
	kind: 'person',
	kind_label: 'People',
	type_ids: [],
	records
});

const groups = [
	group('cast', [record('a', ['i1']), record('b'), record('c')]),
	group('directors', [record('d', ['i2'])])
];

describe('source record view', () => {
	it('reads the filter from the address, all when it is missing or unknown', () => {
		expect(chosenFilter(null)).toBe('all');
		expect(chosenFilter('missing')).toBe('missing');
		expect(chosenFilter('yours')).toBe('yours');
		expect(chosenFilter('nonsense')).toBe('all');
	});

	it('writes the filter to the address only when it is not all', () => {
		expect(recordQuery('all')).toBe('');
		expect(recordQuery('missing')).toBe('?show=missing');
	});

	it('counts what is linked, what is missing and what is yours', () => {
		expect(filterCounts(groups)).toEqual({ all: 4, missing: 2, yours: 2 });
	});

	it('keeps only the records the filter asks for, and drops a group left empty', () => {
		expect(shownGroups(groups, 'all')).toEqual(groups);
		const missing = shownGroups(groups, 'missing');
		expect(missing.map((g) => [g.key, g.records.map((r) => r.external_id)])).toEqual([
			['cast', ['b', 'c']]
		]);
		const yours = shownGroups(groups, 'yours');
		expect(yours.map((g) => [g.key, g.records.map((r) => r.external_id)])).toEqual([
			['cast', ['a']],
			['directors', ['d']]
		]);
	});

	it('says how many of a group are yours', () => {
		expect(haveLine(groups[0])).toBe('You have 1 of 3');
		expect(haveLine(groups[1])).toBe('You have it');
		expect(haveLine(group('none', [record('x'), record('y')]))).toBe('You have none of these');
		expect(haveLine(group('one', [record('x')]))).toBe("You don't have it");
		expect(haveLine(group('all', [record('x', ['i']), record('y', ['j'])]))).toBe('You have all 2');
	});

	it('counts a book you have in another edition as yours, never as missing', () => {
		const books = [group('books', [record('a', ['i1']), record('b', [], ['i2']), record('c')])];
		expect(filterCounts(books)).toEqual({ all: 3, missing: 1, yours: 2 });
		expect(shownGroups(books, 'missing')[0].records.map((r) => r.external_id)).toEqual(['c']);
		expect(shownGroups(books, 'yours')[0].records.map((r) => r.external_id)).toEqual(['a', 'b']);
		expect(haveLine(books[0])).toBe('You have 2 of 3');
	});

	it('links another edition to the item that holds it', () => {
		expect(editionOf(record('b', [], ['i2', 'i3']))).toBe('i2');
		expect(editionOf(record('a', ['i1'], ['i2']))).toBeNull();
		expect(editionOf(record('c'))).toBeNull();
	});
});
