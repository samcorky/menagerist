import { describe, expect, it } from 'vitest';
import { pointOf } from '$lib/field-types/location/format';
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
