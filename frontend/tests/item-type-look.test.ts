import { describe, expect, it } from 'vitest';
import { typeLook } from '$lib/item-type-look';

const types = [
	{ slug: 'person', label: 'Person', icon: 'user', colour: 'blue', parent: null },
	{ slug: 'signature', label: 'Signature', icon: 'pen-line', colour: 'violet', parent: null },
	{ slug: 'actor', label: 'Actor', icon: null, colour: null, parent: 'person' }
];

describe('typeLook', () => {
	it("gives a type's name, icon and colour", () => {
		expect(typeLook('signature', types)).toEqual({
			label: 'Signature',
			icon: 'pen-line',
			colour: 'violet',
			parentLabel: null
		});
	});

	it("draws a subtype with its parent's icon and colour, and names the parent", () => {
		expect(typeLook('actor', types)).toEqual({
			label: 'Actor',
			icon: 'user',
			colour: 'blue',
			parentLabel: 'Person'
		});
	});

	it('shows nothing for an item with no type', () => {
		expect(typeLook(null, types)).toBeNull();
		expect(typeLook(undefined, types)).toBeNull();
	});

	it('names a type that is not loaded, or since deleted, by its slug', () => {
		expect(typeLook('poster', types)).toEqual({
			label: 'poster',
			icon: null,
			colour: null,
			parentLabel: null
		});
	});
});
