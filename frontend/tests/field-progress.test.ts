import { describe, it, expect } from 'vitest';
import { fieldProgress, progressAgainst } from '../src/lib/field-progress';
import type { JsonSchemaProperty } from '../src/lib/schema-types';

const against = (key?: string): JsonSchemaProperty =>
	({
		title: 'Owned',
		type: 'number',
		...(key === undefined ? {} : { 'x-menagerist': { against: key } })
	}) as JsonSchemaProperty;

const values = (found: Record<string, unknown>) => (key: string) => found[key];

describe('a number shown against a total', () => {
	it('names the field that is its total, if it has one', () => {
		expect(progressAgainst(against('members'))).toBe('members');
		expect(progressAgainst(against())).toBeNull();
		expect(progressAgainst(against(''))).toBeNull();
	});

	it('reads as figures and a share of the total', () => {
		expect(fieldProgress(against('members'), 14, values({ members: 20 }))).toEqual({
			done: 14,
			total: 20,
			percent: 70
		});
	});

	it('reads stored numbers, which are text in the form', () => {
		expect(fieldProgress(against('members'), '3', values({ members: '4' }))).toEqual({
			done: 3,
			total: 4,
			percent: 75
		});
	});

	it('shows a full bar once past the total, and keeps the figures as they are', () => {
		expect(fieldProgress(against('members'), 22, values({ members: 20 }))).toEqual({
			done: 22,
			total: 20,
			percent: 100
		});
	});

	it('is a plain number when there is no total to be a share of', () => {
		const prop = against('members');
		expect(fieldProgress(against(), 3, values({}))).toBeNull();
		expect(fieldProgress(prop, 3, values({}))).toBeNull();
		expect(fieldProgress(prop, 3, values({ members: 0 }))).toBeNull();
		expect(fieldProgress(prop, 3, values({ members: null }))).toBeNull();
		expect(fieldProgress(prop, 3, values({ members: 'many' }))).toBeNull();
		expect(fieldProgress(prop, null, values({ members: 4 }))).toBeNull();
		expect(fieldProgress(prop, '', values({ members: 4 }))).toBeNull();
	});
});
