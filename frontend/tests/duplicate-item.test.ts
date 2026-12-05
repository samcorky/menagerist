import { describe, expect, it } from 'vitest';
import {
	DEFAULT_DUPLICATE_CHOICES,
	defaultCopyName,
	duplicateBody,
	linksToOriginal,
	nameForType,
	typeOptions
} from '../src/lib/duplicate-item';
import type { EdgeTypeResponse } from '../src/lib/api/client';

describe('defaultCopyName', () => {
	it('prefixes the original name', () => {
		expect(defaultCopyName('Alien')).toBe('Copy of Alien');
	});
});

describe('duplicateBody', () => {
	it('copies only the collections by default', () => {
		expect(duplicateBody('Alien 2', DEFAULT_DUPLICATE_CHOICES)).toEqual({
			name: 'Alien 2',
			copy_relationships: false,
			copy_media: false,
			copy_cover: false,
			copy_collections: true
		});
	});

	it('maps each choice to its own flag', () => {
		expect(
			duplicateBody('Alien 2', {
				connections: true,
				media: false,
				cover: true,
				collections: false
			})
		).toEqual({
			name: 'Alien 2',
			copy_relationships: true,
			copy_media: false,
			copy_cover: true,
			copy_collections: false
		});
	});

	it('trims the name', () => {
		expect(duplicateBody('  Alien 2  ', DEFAULT_DUPLICATE_CHOICES).name).toBe('Alien 2');
	});
});

describe('duplicating as another type', () => {
	it('sends the new type, and whether to keep the rest', () => {
		const body = duplicateBody('K', DEFAULT_DUPLICATE_CHOICES, { type: 'person', keepRest: true });
		expect(body).toMatchObject({ type: 'person', keep_unmatched: true });
		expect(body).not.toHaveProperty('clear_type');
	});

	it('asks for no type outright', () => {
		const body = duplicateBody('K', DEFAULT_DUPLICATE_CHOICES, { type: null, keepRest: false });
		expect(body).toMatchObject({ clear_type: true, keep_unmatched: false });
		expect(body).not.toHaveProperty('type');
	});

	it('keeps the name for another type, and offers a copy name for the same', () => {
		expect(nameForType('Copy of Keanu', 'Keanu', true)).toBe('Keanu');
		expect(nameForType('Keanu', 'Keanu', false)).toBe('Copy of Keanu');
	});

	it('leaves a name the person typed alone', () => {
		expect(nameForType('Neo', 'Keanu', true)).toBe('Neo');
		expect(nameForType('Neo', 'Keanu', false)).toBe('Neo');
	});

	it('lists types by name, a subtype under its parent', () => {
		const types = [
			{ slug: 'poster', label: 'Poster', parent: null },
			{ slug: 'actor', label: 'Actor', parent: 'person' },
			{ slug: 'person', label: 'Person', parent: null }
		];
		expect(typeOptions(types)).toEqual([
			{ value: 'person', label: 'Person' },
			{ value: 'actor', label: 'Person › Actor' },
			{ value: 'poster', label: 'Poster' }
		]);
	});

	it('offers the connections that can join the original to the copy', () => {
		const edge = (slug: string, source_types: string[], target_types: string[]) =>
			({
				slug,
				label: slug,
				source_types,
				target_types,
				directional: false,
				reverse_label: null,
				parent: null
			}) as unknown as EdgeTypeResponse;
		const found = linksToOriginal(
			[
				edge('signed-by', ['signature'], ['person']),
				edge('signed', ['person'], ['signature']),
				edge('shelved', ['signature'], ['shelf'])
			],
			'signature',
			'person'
		);
		expect(found.map((c) => [c.typeSlug, c.reverse])).toEqual([
			['signed-by', false],
			['signed', true]
		]);
	});
});
