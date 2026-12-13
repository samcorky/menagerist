import { describe, expect, it } from 'vitest';
import { placesAt } from '$lib/field-types/location/place-fields';
import type { Catalogue, FieldInfo } from '$lib/query/fields';

const field = (
	key: string,
	label: string,
	extra: Partial<FieldInfo> = {},
	meta = {}
): FieldInfo => ({
	type: 'person',
	typeLabel: 'Person',
	key,
	label,
	kind: 'location',
	archived: false,
	prop: { type: 'object', 'x-menagerist': { kind: 'location', ...meta } } as FieldInfo['prop'],
	...extra
});

const catalogue = {
	fields: [
		field('born', 'Born in'),
		field('home', 'Lives in', {}, { precision: '10km' }),
		field('gone', 'Old', { archived: true }),
		field('tour', 'Tour › Venue', { subKey: 'venue' })
	]
} as Catalogue;

const area = { south: 50, west: -6, north: 52, east: 0 };
const london = { lat: 51.5074, lon: -0.1278, label: 'London' };
const paris = { lat: 48.8566, lon: 2.3522 };

describe('which fields put an item at a spot', () => {
	it('names each field whose place is there, and no other', () => {
		const item = {
			type: 'person',
			attributes: { born: london, gone: london, home: paris, tour: [{ venue: london }, {}] }
		};
		expect(placesAt(item, catalogue, area, null)).toEqual([
			{ field: 'Born in', place: 'London (51.5074, -0.1278)' },
			{ field: 'Tour › Venue', place: 'London (51.5074, -0.1278)' }
		]);
		expect(placesAt(item, catalogue, area, { key: 'tour', sub_key: 'venue' })).toEqual([
			{ field: 'Tour › Venue', place: 'London (51.5074, -0.1278)' }
		]);
	});

	it('shows a place no more precisely than its field allows', () => {
		const item = { type: 'person', attributes: { home: london } };
		expect(placesAt(item, catalogue, area, null)).toEqual([
			{ field: 'Lives in', place: '51.5, -0.1' }
		]);
	});

	it('reads the fields an item has of its own, across the 180th meridian', () => {
		const item = {
			attributes: { spot: { lat: 0, lon: -179.5 } },
			extra_schema: {
				properties: { spot: { title: 'Sighted', 'x-menagerist': { kind: 'location' } } }
			}
		};
		const across = { south: -1, west: 179, north: 1, east: -179 };
		expect(placesAt(item, catalogue, across, null)).toEqual([
			{ field: 'Sighted', place: '0, -179.5' }
		]);
		expect(placesAt(item, catalogue, area, null)).toEqual([]);
	});
});
