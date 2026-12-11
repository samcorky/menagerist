import { describe, expect, it } from 'vitest';
import { fromMetres, isBoxValue, isNearValue, toMetres } from '$lib/query/place';
import { conditionProblem, operatorLabel, valueShape } from '$lib/query/builder';
import type { Catalogue } from '$lib/query/fields';
import { describeCondition, type SummaryLookup } from '$lib/query/summary';
import type { Condition } from '$lib/query/types';

const near = { lat: 50.26, lon: -5.05, radius_m: 5000 };
const box = { south: 49.9, west: -5.8, north: 50.9, east: -4.2 };

const catalogue = {
	fields: [{ type: 'gig', key: 'where', label: 'Where', kind: 'location', prop: {} }],
	types: [],
	saved: [],
	mediaSets: []
} as unknown as Catalogue;
const lookup: SummaryLookup = {
	typeLabel: () => 'Gig',
	fieldLabel: () => 'Where',
	fieldKind: () => 'location',
	// A field formatter knows places, not searches, and must not be asked about one.
	formatValue: () => ''
};
const row = (op: string, value?: unknown) =>
	({ kind: 'field', type: 'gig', key: 'where', op, value }) as Condition;

describe('distances', () => {
	it('turns what is typed into metres and back', () => {
		expect(toMetres(5, 'kilometres')).toBe(5000);
		expect(toMetres(3, 'miles')).toBe(4828);
		expect(fromMetres(4828, 'miles')).toBe(3);
	});
});

describe('place values', () => {
	it('accepts only a whole, possible place', () => {
		expect(isNearValue(near)).toBe(true);
		expect(isNearValue({ lat: 50, lon: 0 })).toBe(false);
		expect(isNearValue({ ...near, radius_m: 0 })).toBe(false);
		expect(isNearValue({ ...near, lat: 91 })).toBe(false);
		expect(isBoxValue(box)).toBe(true);
		expect(isBoxValue({ ...box, south: 51 })).toBe(false);
		expect(isBoxValue(null)).toBe(false);
	});
});

describe('location conditions', () => {
	it('asks for each value with its own input', () => {
		expect(valueShape('location', 'near')).toBe('near');
		expect(valueShape('location', 'within')).toBe('box');
		expect(valueShape('location', 'empty')).toBe('none');
		expect(operatorLabel('location', 'not_empty')).toBe('is set');
		expect(operatorLabel('location', 'empty')).toBe('is not set');
	});

	it('holds a row back until its place is complete', () => {
		expect(conditionProblem(row('near', { radius_m: 5000 }), catalogue)).toMatch(/position/);
		expect(conditionProblem(row('within', { south: 1 }), catalogue)).toMatch(/edges/);
		expect(conditionProblem(row('near', near), catalogue)).toBeNull();
		expect(conditionProblem(row('within', box), catalogue)).toBeNull();
		expect(conditionProblem(row('empty'), catalogue)).toBeNull();
	});

	it('says where it is looking, in the chosen units', () => {
		expect(describeCondition(row('near', near), lookup)).toBe(
			'Gig: Where is within 5 km of 50.26, -5.05'
		);
		expect(describeCondition(row('near', near), { ...lookup, distanceUnits: () => 'miles' })).toBe(
			'Gig: Where is within 3.11 miles of 50.26, -5.05'
		);
		expect(describeCondition(row('within', box), lookup)).toBe(
			'Gig: Where is inside the box latitude 49.9 to 50.9, longitude -5.8 to -4.2'
		);
		expect(describeCondition(row('empty'), lookup)).toBe('Gig: Where is not set');
	});
});
