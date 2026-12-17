import { describe, expect, it } from 'vitest';
import type { EdgeTypeResponse } from '$lib/api/client';
import { detailField, detailValues, shownOnConnection, textFields } from '$lib/link-detail';

const withFields = (properties: Record<string, unknown> | null) =>
	({
		slug: 'stars',
		label: 'Stars',
		attributes_schema: properties ? { type: 'object', properties } : null
	}) as unknown as EdgeTypeResponse;

const text = (title: string) => ({ type: 'string', title });

describe('textFields', () => {
	it('lists the plain text fields of a connection type, with their titles', () => {
		const type = withFields({
			part: text('Part played'),
			billing: { type: 'integer', title: 'Billing' },
			since: { type: 'string', format: 'date', title: 'Since' },
			rank: { type: 'string', enum: ['lead', 'support'], title: 'Rank' }
		});
		expect(textFields(type)).toEqual([{ key: 'part', title: 'Part played' }]);
	});

	it('falls back to the key when a field has no title', () => {
		expect(textFields(withFields({ note: { type: 'string' } }))).toEqual([
			{ key: 'note', title: 'note' }
		]);
	});

	it('has none for a connection type without fields', () => {
		expect(textFields(withFields(null))).toEqual([]);
	});
});

describe('detailField', () => {
	const one = [{ key: 'part', title: 'Part played' }];
	const two = [...one, { key: 'note', title: 'Note' }];

	it('is the only text field when there is just one', () => {
		expect(detailField(one, undefined)).toBe('part');
	});

	it('is the field the person chose, when it is one of them', () => {
		expect(detailField(two, 'note')).toBe('note');
	});

	it('is the field the connection type remembers, behind the one chosen now', () => {
		expect(detailField(two, undefined, 'note')).toBe('note');
		expect(detailField(two, 'part', 'note')).toBe('part');
		expect(detailField(two, undefined, 'gone')).toBeNull();
	});

	it('is none with several to choose from and no choice made', () => {
		expect(detailField(two, undefined)).toBeNull();
		expect(detailField(two, 'gone')).toBeNull();
	});

	it('is none when there are no text fields', () => {
		expect(detailField([], undefined)).toBeNull();
	});
});

describe('detailValues', () => {
	it('gives each item with a detail its value under the field', () => {
		expect(
			detailValues(
				[
					{ itemId: 'a', detail: 'Marty McFly' },
					{ itemId: 'b', detail: null },
					{ itemId: 'c', detail: '  ' },
					{ itemId: 'd', detail: 'Doc Brown' }
				],
				'part'
			)
		).toEqual({ a: { part: 'Marty McFly' }, d: { part: 'Doc Brown' } });
	});

	it('joins the details of an item that is listed twice', () => {
		expect(
			detailValues(
				[
					{ itemId: 'a', detail: 'Nick Rivers' },
					{ itemId: 'a', detail: 'Nick Rivers' },
					{ itemId: 'a', detail: 'Singer' }
				],
				'part'
			)
		).toEqual({ a: { part: 'Nick Rivers, Singer' } });
	});
});

describe('shownOnConnection', () => {
	const schema = (highlighted: string[]) => ({
		type: 'object',
		properties: { part: text('Part played'), note: text('Note') },
		'x-menagerist': { highlights: { connection: highlighted.map((key) => ({ key })) } }
	});
	const typeWith = (highlighted: string[]) =>
		({ attributes_schema: schema(highlighted) }) as unknown as EdgeTypeResponse;

	it('is true when the connection type highlights the field for connections', () => {
		expect(shownOnConnection(typeWith(['part']), 'part')).toBe(true);
	});

	it('is false when it highlights other fields or none', () => {
		expect(shownOnConnection(typeWith(['note']), 'part')).toBe(false);
		expect(shownOnConnection(typeWith([]), 'part')).toBe(false);
	});
});
