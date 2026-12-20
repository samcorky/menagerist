import { describe, it, expect } from 'vitest';
import { connectionFields, itemFields } from '../src/lib/related-fields';

const film = {
	label: 'Film',
	attributes_schema: {
		type: 'object',
		properties: {
			rating: { title: 'Rating', type: 'number' },
			seen: { title: 'Seen', type: 'string', format: 'date' },
			title: { title: 'Title', type: 'string' },
			old: { title: 'Old', type: 'number', 'x-menagerist': { archived: true } },
			age: {
				title: 'Age',
				'x-menagerist': { kind: 'computed', result: 'number', expression: { v: 1, expr: {} } }
			}
		}
	}
};
const book = {
	label: 'Book',
	attributes_schema: { type: 'object', properties: { rating: { title: 'Score', type: 'number' } } }
};

describe('the fields a formula can read off connected items', () => {
	it('lists numbers and dates only, once per key, with the types that have it', () => {
		const found = itemFields([film, book]);
		expect(found.map((f) => [f.key, f.label, f.type, f.on])).toEqual([
			['rating', 'Rating (Film, Book)', 'number', 'item'],
			['seen', 'Seen (Film)', 'date', 'item']
		]);
	});

	it('leaves out text, archived and worked-out fields, and reads an applied schema first', () => {
		const keys = itemFields([film]).map((f) => f.key);
		expect(keys).not.toContain('title');
		expect(keys).not.toContain('old');
		expect(keys).not.toContain('age');
		const applied = {
			label: 'Sub',
			attributes_schema: {},
			effective_schema: book.attributes_schema
		};
		expect(itemFields([applied]).map((f) => f.key)).toEqual(['rating']);
		expect(itemFields([{ label: 'None' }])).toEqual([]);
	});

	it("reads a connection type's own fields as read from the connection", () => {
		const found = connectionFields([
			{ label: 'Signed', attributes_schema: film.attributes_schema }
		]);
		expect(found.map((f) => [f.key, f.on])).toEqual([
			['rating', 'connection'],
			['seen', 'connection']
		]);
	});
});
