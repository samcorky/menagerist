import { describe, expect, it } from 'vitest';
import '$lib/field-types';
import { descriptorForProp, fieldFromProperty, propertyFromField } from '$lib/field-types';
import type { JsonSchemaProperty } from '$lib/json-schema';
import { getDescriptor } from '$lib/field-types/registry';
import {
	acceptsFile,
	coverAllowed,
	DEFAULT_SET,
	destinations,
	groupBySet,
	mediaSetsOf,
	setFor,
	setKeyFor
} from '$lib/media-sets';

const schema = {
	type: 'object',
	properties: {
		name: { type: 'string', title: 'Name', 'x-menagerist': { kind: 'text' } },
		box: {
			type: 'null',
			title: 'Photos of the box',
			'x-menagerist': { kind: 'media', display: 'images', cover: 'yes' }
		},
		receipts: {
			type: 'null',
			title: 'Receipt scans',
			'x-menagerist': { kind: 'media', display: 'any', cover: 'no' }
		},
		old: {
			type: 'null',
			title: 'Old set',
			'x-menagerist': { kind: 'media', archived: true }
		}
	}
};

describe('the media set field kind', () => {
	it('is a kind of its own that holds no value and is never searched or shown on cards', () => {
		const media = getDescriptor('media');
		expect(media?.label).toBe('Media set');
		expect(media?.valueless).toBe(true);
		expect(media?.searchable).toBe(false);
		expect(media?.highlightable).toBeFalsy();
	});

	it('is recognised from a property and keeps its settings through the editor', () => {
		const prop = schema.properties.box as unknown as JsonSchemaProperty;
		expect(descriptorForProp(prop)?.kind).toBe('media');

		const field = fieldFromProperty('box', prop, false);
		expect(field.kind).toBe('media');
		expect(field.label).toBe('Photos of the box');

		const written = propertyFromField(field) as unknown as Record<string, unknown>;
		expect(written.type).toBe('null');
		expect(written.title).toBe('Photos of the box');
		expect(written['x-menagerist']).toMatchObject({ kind: 'media', display: 'images' });
	});
});

describe('editing a media set', () => {
	it('saves a changed cover setting over the one it was loaded with', () => {
		const prop = schema.properties.box as unknown as JsonSchemaProperty;
		const field = fieldFromProperty('box', prop, false);
		expect(field.config?.cover).toBe('yes');

		const edited = propertyFromField({
			...field,
			config: { ...field.config, cover: 'no' }
		}) as unknown as Record<string, unknown>;

		expect(edited['x-menagerist']).toMatchObject({ kind: 'media', cover: 'no' });
	});
});

describe('mediaSetsOf', () => {
	it("lists a type's sets in field order with their rules, leaving out archived ones", () => {
		expect(mediaSetsOf(schema)).toEqual([
			{ key: 'box', label: 'Photos of the box', imagesOnly: true, canBeCover: true },
			{ key: 'receipts', label: 'Receipt scans', imagesOnly: false, canBeCover: false }
		]);
	});

	it("follows the type's field layout, not the order the schema happens to store", () => {
		const laidOut = {
			...schema,
			'x-menagerist': { layout: [{ key: 'name' }, { key: 'receipts' }, { key: 'box' }] }
		};
		expect(mediaSetsOf(laidOut).map((set) => set.key)).toEqual(['receipts', 'box']);
	});

	it('finds a set inside a section of the layout', () => {
		const sectioned = {
			...schema,
			'x-menagerist': {
				layout: [
					{ key: 'name' },
					{ section: 'Papers', id: 'papers', items: [{ key: 'receipts' }] },
					{ key: 'box' }
				]
			}
		};
		expect(mediaSetsOf(sectioned).map((set) => set.key)).toEqual(['receipts', 'box']);
	});

	it('has none for a schema without them, or without a schema', () => {
		expect(mediaSetsOf({ type: 'object', properties: {} })).toEqual([]);
		expect(mediaSetsOf(null)).toEqual([]);
	});

	it('reads a set with no settings as taking any file and able to be the cover', () => {
		const bare = {
			type: 'object',
			properties: { a: { type: 'null', title: 'A', 'x-menagerist': { kind: 'media' } } }
		};
		expect(mediaSetsOf(bare)).toEqual([
			{ key: 'a', label: 'A', imagesOnly: false, canBeCover: true }
		]);
	});
});

describe('setFor and setKeyFor', () => {
	const sets = mediaSetsOf(schema);

	it("finds a file's set, and treats no key or one the type no longer has as the default set", () => {
		expect(setFor(sets, 'box')?.label).toBe('Photos of the box');
		expect(setFor(sets, null)).toBeNull();
		expect(setFor(sets, 'gone')).toBeNull();
		expect(setKeyFor(sets, 'box')).toBe('box');
		expect(setKeyFor(sets, 'gone')).toBeNull();
	});

	it('names the default set', () => {
		expect(DEFAULT_SET.label).toBe('Photos');
	});
});

const file = (id: string, type: string, key: string | null) => ({
	id,
	content_type: type,
	field_key: key
});

describe('groupBySet', () => {
	const sets = mediaSetsOf(schema);

	it('puts each file in its set, the default set first, then the sets in order', () => {
		const groups = groupBySet(sets, [
			file('a', 'image/jpeg', 'receipts'),
			file('b', 'image/jpeg', null),
			file('c', 'image/jpeg', 'box'),
			file('d', 'image/jpeg', 'receipts')
		]);

		expect(groups.map((g) => [g.set?.key ?? null, g.files.map((f) => f.id)])).toEqual([
			[null, ['b']],
			['box', ['c']],
			['receipts', ['a', 'd']]
		]);
	});

	it('keeps a file whose set has gone in the default set', () => {
		const [fallback] = groupBySet(sets, [file('a', 'image/jpeg', 'gone')]);
		expect(fallback.set).toBeNull();
		expect(fallback.files.map((f) => f.id)).toEqual(['a']);
	});

	it('lists every set even when empty, so each can be added to', () => {
		expect(groupBySet(sets, []).map((g) => g.set?.key ?? null)).toEqual([null, 'box', 'receipts']);
	});

	it('is one group of the default set when a type has no sets', () => {
		const groups = groupBySet([], [file('a', 'image/jpeg', null), file('b', 'image/jpeg', 'x')]);
		expect(groups).toHaveLength(1);
		expect(groups[0].files).toHaveLength(2);
	});
});

describe('acceptsFile', () => {
	it('lets a pictures-only set take pictures alone, and any other set anything', () => {
		const [box, receipts] = mediaSetsOf(schema);
		expect(acceptsFile(box, 'image/png')).toBe(true);
		expect(acceptsFile(box, 'application/pdf')).toBe(false);
		expect(acceptsFile(receipts, 'application/pdf')).toBe(true);
		expect(acceptsFile(null, 'application/pdf')).toBe(true);
	});
});

describe('coverAllowed', () => {
	it('is true for the default set and any set that can supply it', () => {
		const [box, receipts] = mediaSetsOf(schema);
		expect(coverAllowed(null)).toBe(true);
		expect(coverAllowed(box)).toBe(true);
		expect(coverAllowed(receipts)).toBe(false);
	});
});

describe('destinations', () => {
	const sets = mediaSetsOf(schema);

	it('offers every other set the file fits, and the default set when it is in one', () => {
		expect(destinations(sets, file('a', 'image/jpeg', 'box')).map((d) => d.key)).toEqual([
			null,
			'receipts'
		]);
		expect(destinations(sets, file('b', 'application/pdf', null)).map((d) => d.key)).toEqual([
			'receipts'
		]);
	});

	it('offers nothing when the type has no sets', () => {
		expect(destinations([], file('a', 'image/jpeg', null))).toEqual([]);
	});
});
