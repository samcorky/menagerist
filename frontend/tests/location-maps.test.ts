import { describe, expect, it } from 'vitest';
import { blurGroups } from '$lib/field-types/location/map-places';
import { coarsest, pointOf } from '$lib/field-types/location/format';
import { mapApp, mapLink, MAP_APPS } from '$lib/field-types/location/maps';
import { parsePosition } from '$lib/field-types/location/parse';

const point = { lat: 51.5074, lon: -0.1278 };

describe('open in maps', () => {
	it.each(MAP_APPS)('makes a link for %s that reads back as the same point', (app) => {
		expect(parsePosition(mapLink(point, app))).toEqual(point);
	});

	it('names the place for Apple Maps', () => {
		expect(mapLink(point, 'apple', 'A & B')).toContain('q=A%20%26%20B');
	});

	it('falls back to OpenStreetMap', () => {
		expect(mapApp(undefined)).toBe('openstreetmap');
		expect(mapApp('nonsense')).toBe('openstreetmap');
		expect(mapApp('google')).toBe('google');
	});

	it('has no point until both halves can be read', () => {
		expect(pointOf({ lat: '51.5074', lon: '-0.1278' })).toEqual(point);
		expect(pointOf({ lat: 51.5 })).toBeNull();
		expect(pointOf(null)).toBeNull();
	});
});

describe('a map of reduced places', () => {
	const group = {
		count: 1,
		lat: 50.263201,
		lon: -5.051034,
		area: { south: 50.263201, west: -5.051034, north: 50.263201, east: -5.051034 },
		items: []
	};

	it('rounds each group and widens its box to whole steps', () => {
		expect(blurGroups([group], '1km')).toEqual([
			{
				...group,
				lat: 50.26,
				lon: -5.05,
				area: { south: 50.26, west: -5.06, north: 50.27, east: -5.05 }
			}
		]);
	});

	it('leaves exact places as they are', () => {
		expect(blurGroups([group], 'exact')).toEqual([group]);
	});

	it('shows several fields at the least precise of them', () => {
		expect(coarsest(['exact', '1km', '100m'])).toBe('1km');
		expect(coarsest([])).toBe('exact');
	});
});
