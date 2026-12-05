import { describe, expect, it } from 'vitest';
import { createOffer, isNamed } from '../src/lib/connect-create';

const types = [
	{ slug: 'person', label: 'Person', parent: null },
	{ slug: 'actor', label: 'Actor', parent: 'person' },
	{ slug: 'poster', label: 'Poster', parent: null }
];
const limited = { source_types: [], target_types: ['person'] };
const open = { source_types: [], target_types: [] };

describe('createOffer', () => {
	it('offers the typed name as each type the other end allows, subtypes included', () => {
		expect(createOffer(limited, types, '  Val Kilmer ', 'Top Secret! poster')).toEqual({
			name: 'Val Kilmer',
			choices: [
				{ type: 'person', label: 'Person' },
				{ type: 'actor', label: 'Actor' }
			]
		});
	});

	it("suggests this item's name while nothing is typed", () => {
		expect(createOffer(limited, types, ' ', 'Val Kilmer')?.name).toBe('Val Kilmer');
	});

	it('offers no type first, then every type, where the end is open', () => {
		expect(createOffer(open, types, 'Val', 'x')?.choices.map((c) => c.type)).toEqual([
			null,
			'person',
			'actor',
			'poster'
		]);
	});

	it('offers nothing until a relationship is chosen', () => {
		expect(createOffer(undefined, types, 'Val', 'x')).toBeNull();
	});

	it('offers nothing where every allowed type has been deleted', () => {
		expect(createOffer({ target_types: ['gone'] }, types, 'Val', 'x')).toBeNull();
	});

	it('offers nothing with no name to give', () => {
		expect(createOffer(open, types, '', '')).toBeNull();
	});
});

describe('createOffer with items already picked', () => {
	it('does not offer a name that is already picked, whatever its case', () => {
		expect(createOffer(open, types, 'val kilmer', 'x', ['Val Kilmer'])).toBeNull();
	});

	it('still offers a different name', () => {
		expect(createOffer(open, types, 'Val', 'x', ['Val Kilmer'])?.name).toBe('Val');
	});
});

describe('isNamed', () => {
	it('matches the same name whatever its case, accents or outer spaces', () => {
		expect(isNamed({ name: ' Zoë Kravitz' }, 'zoe kravitz ')).toBe(true);
	});

	it('does not match a name that only contains it', () => {
		expect(isNamed({ name: 'Val Kilmer signature' }, 'Val Kilmer')).toBe(false);
	});
});
