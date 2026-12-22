import { describe, it, expect } from 'vitest';
import { fieldText } from '../src/lib/field-types';
import type { JsonSchemaProperty } from '../src/lib/schema-types';

const prop = (shape: object, kind?: string): JsonSchemaProperty =>
	({ title: 'F', ...shape, ...(kind ? { 'x-menagerist': { kind } } : {}) }) as JsonSchemaProperty;

describe('a field value as plain text', () => {
	it('is worded by the kind when it has its own words', () => {
		expect(fieldText(prop({ type: 'number' }, 'rating'), 4)).toBe('4 stars');
		expect(fieldText(prop({ type: 'number' }, 'rating'), 1)).toBe('1 star');
		expect(fieldText(prop({ type: 'boolean' }), true)).toBe('yes');
		expect(fieldText(prop({ type: 'boolean' }), false)).toBe('no');
		expect(
			fieldText(
				prop({ type: 'array', items: { type: 'string', enum: ['CD', 'Tape'] }, uniqueItems: true }),
				['CD', 'Tape']
			)
		).toBe('CD, Tape');
	});

	it('is the value as it is for words, numbers and lists of them', () => {
		expect(fieldText(prop({ type: 'string' }), 'Hello')).toBe('Hello');
		expect(fieldText(prop({ type: 'number' }), 12)).toBe('12');
		expect(fieldText(prop({ type: 'array', items: { type: 'string' } }), ['a', 'b'])).toBe('a, b');
	});

	it('is null when there is nothing to say, or the value is not text-shaped', () => {
		expect(fieldText(prop({ type: 'string' }), '')).toBeNull();
		expect(fieldText(prop({ type: 'string' }), null)).toBeNull();
		expect(fieldText(prop({ type: 'array', items: { type: 'string' } }), [])).toBeNull();
		expect(fieldText(prop({ type: 'object' }), { a: 1 })).toBeNull();
		expect(fieldText(prop({ type: 'number' }, 'rating'), 'x')).toBeNull();
	});
});
