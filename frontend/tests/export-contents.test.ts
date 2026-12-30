import { describe, expect, it } from 'vitest';
import { contentsList, contentsText } from '$lib/export-contents';

const none = {
	items: 0,
	connections: 0,
	item_types: 0,
	connection_types: 0,
	saved_fields: 0,
	collections: 0
};

describe('what an export holds', () => {
	it('names one kind on its own, in the singular when there is one', () => {
		expect(contentsList({ ...none, connection_types: 1 })).toBe('1 connection type');
		expect(contentsList({ ...none, item_types: 2 })).toBe('2 item types');
	});

	it('lists several kinds in a set order, joined with "and"', () => {
		const contents = { ...none, saved_fields: 4, items: 1200, item_types: 1, connections: 3 };
		expect(contentsList(contents)).toBe(
			'1,200 items, 3 connections, 1 item type and 4 saved fields'
		);
	});

	it('says so when there is nothing', () => {
		expect(contentsList(none)).toBe('nothing');
	});

	it('opens the export step with a sentence', () => {
		expect(contentsText({ ...none, collections: 1, items: 2 })).toBe(
			'The file will hold 2 items and 1 collection.'
		);
	});
});
