import { describe, expect, it } from 'vitest';
import { swapped } from '$lib/move';
import { movedRow, movedToSection, placeOf, type EditorItem } from '$lib/schema-editor-items';
import type { EditorField } from '$lib/schema-types';

const field = (key: string): EditorField => ({
	key,
	label: key,
	kind: 'text',
	required: false,
	options: [],
	subFields: []
});
const section = (id: string, ...keys: string[]): EditorItem => ({
	_section: true,
	id,
	sectionLabel: id,
	fields: keys.map(field)
});
const keys = (items: EditorItem[] | null) =>
	items?.map((item) =>
		'_section' in item ? `${item.id}(${item.fields.map((f) => f.key).join(',')})` : item.key
	);

describe('moving an entry in a list', () => {
	it('swaps it with its neighbour, but not past either end', () => {
		expect(swapped(['a', 'b', 'c'], 1, -1)).toEqual(['b', 'a', 'c']);
		expect(swapped(['a', 'b', 'c'], 1, 1)).toEqual(['a', 'c', 'b']);
		expect(swapped(['a', 'b'], 0, -1)).toBeNull();
		expect(swapped(['a', 'b'], 1, 1)).toBeNull();
		expect(swapped(['a'], -1, 1)).toBeNull();
	});
});

describe("a row of an item type's fields", () => {
	const items = [field('title'), section('Buying', 'price', 'shop'), field('notes')];

	it('moves among the top-level rows, a section as a whole', () => {
		expect(keys(movedRow(items, { index: 1 }, -1))).toEqual([
			'Buying(price,shop)',
			'title',
			'notes'
		]);
		expect(keys(movedRow(items, { index: 0 }, 1))).toEqual([
			'Buying(price,shop)',
			'title',
			'notes'
		]);
		expect(movedRow(items, { index: 2 }, 1)).toBeNull();
	});

	it('moves within its section, and not out of it', () => {
		expect(keys(movedRow(items, { index: 1, field: 0 }, 1))).toEqual([
			'title',
			'Buying(shop,price)',
			'notes'
		]);
		expect(movedRow(items, { index: 1, field: 0 }, -1)).toBeNull();
		expect(movedRow(items, { index: 0, field: 0 }, 1)).toBeNull();
	});

	it('goes to the end of another section, or out to just below its own', () => {
		const two = [...items, section('Selling', 'sold')];
		expect(keys(movedToSection(two, { index: 0 }, 1))).toEqual([
			'Buying(price,shop,title)',
			'notes',
			'Selling(sold)'
		]);
		expect(keys(movedToSection(two, { index: 1, field: 0 }, 3))).toEqual([
			'title',
			'Buying(shop)',
			'notes',
			'Selling(sold,price)'
		]);
		expect(keys(movedToSection(two, { index: 3, field: 0 }, null))).toEqual([
			'title',
			'Buying(price,shop)',
			'notes',
			'Selling()',
			'sold'
		]);
	});

	it('stays put where that makes no sense', () => {
		expect(movedToSection(items, { index: 1, field: 0 }, 1)).toBeNull();
		expect(movedToSection(items, { index: 0 }, null)).toBeNull();
		expect(movedToSection(items, { index: 0 }, 2)).toBeNull();
		expect(movedToSection(items, { index: 1 }, 1)).toBeNull();
		expect(movedToSection(items, { index: 1, field: 5 }, null)).toBeNull();
		expect(movedToSection(items, { index: 0 }, 9)).toBeNull();
	});

	it('says its place among its neighbours', () => {
		expect(placeOf(items, { index: 2 })).toEqual({ place: 3, of: 3 });
		expect(placeOf(items, { index: 1, field: 1 })).toEqual({ place: 2, of: 2 });
		expect(placeOf(items, { index: 0, field: 0 })).toEqual({ place: 1, of: 0 });
	});
});
