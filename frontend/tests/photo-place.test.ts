import { describe, expect, it } from 'vitest';
import type { NodeTypeResponse } from '$lib/api/client';
import { emptyEdgeLocationField, emptyLocationField } from '$lib/photo-place.svelte';

const location = (title: string) => ({
	title,
	type: 'object',
	'x-menagerist': { kind: 'location' }
});
const types = [
	{
		slug: 'find',
		attributes_schema: {
			type: 'object',
			properties: { note: { title: 'Note', type: 'string' }, found: location('Found at') }
		}
	}
] as unknown as NodeTypeResponse[];

const item = (attributes: Record<string, unknown>, type: string | null = 'find') => ({
	type,
	attributes,
	extra_schema: null
});

describe('emptyLocationField', () => {
	it('is the first location field holding nothing', () => {
		expect(emptyLocationField(item({}), types)).toEqual({ key: 'found', title: 'Found at' });
	});

	it('never offers to write over a place', () => {
		expect(emptyLocationField(item({ found: { lat: 1, lon: 2 } }), types)).toBeNull();
	});

	it('finds none on an item with nowhere to keep one', () => {
		expect(emptyLocationField(item({}, null), types)).toBeNull();
	});
});

describe('emptyEdgeLocationField', () => {
	const edgeTypes = [
		{
			slug: 'met',
			attributes_schema: { type: 'object', properties: { where: location('Met at') } }
		},
		{ slug: 'plain', attributes_schema: null }
	];

	it('is the first location field of the connection holding nothing', () => {
		expect(emptyEdgeLocationField({ type: 'met', attributes: {} }, edgeTypes)).toEqual({
			key: 'where',
			title: 'Met at'
		});
	});

	it('never offers to write over a place', () => {
		const attributes = { where: { lat: 1, lon: 2 } };
		expect(emptyEdgeLocationField({ type: 'met', attributes }, edgeTypes)).toBeNull();
	});

	it('finds none on a connection type with no fields', () => {
		expect(emptyEdgeLocationField({ type: 'plain', attributes: {} }, edgeTypes)).toBeNull();
	});
});
