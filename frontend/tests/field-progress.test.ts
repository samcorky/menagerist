import { describe, it, expect } from 'vitest';
import { fieldProgress, progressFields } from '../src/lib/field-progress';
import type { JsonSchemaProperty } from '../src/lib/schema-types';

const progress = (done?: string, total?: string): JsonSchemaProperty =>
	({
		title: 'How far',
		type: 'null',
		'x-menagerist': { kind: 'progress', ...(done ? { done } : {}), ...(total ? { total } : {}) }
	}) as JsonSchemaProperty;

const values = (found: Record<string, unknown>) => (key: string) => found[key];

describe('a progress field', () => {
	it('names the two fields it reads, if it names both', () => {
		expect(progressFields(progress('owned', 'members'))).toEqual({
			done: 'owned',
			total: 'members'
		});
		expect(progressFields(progress('owned'))).toBeNull();
		expect(progressFields(progress(undefined, 'members'))).toBeNull();
		expect(progressFields({ type: 'number' } as JsonSchemaProperty)).toBeNull();
	});

	it('reads as figures and a share of the total', () => {
		expect(fieldProgress(progress('owned', 'members'), values({ owned: 14, members: 20 }))).toEqual(
			{ done: 14, total: 20, percent: 70 }
		);
	});

	it('reads stored numbers, which are text in the form', () => {
		expect(
			fieldProgress(progress('owned', 'members'), values({ owned: '3', members: '4' }))
		).toEqual({ done: 3, total: 4, percent: 75 });
	});

	it('shows a full bar once past the total, and keeps the figures as they are', () => {
		expect(fieldProgress(progress('owned', 'members'), values({ owned: 22, members: 20 }))).toEqual(
			{ done: 22, total: 20, percent: 100 }
		);
	});

	it('shows nothing when there is no total to be a share of', () => {
		const prop = progress('owned', 'members');
		expect(fieldProgress(progress(), values({}))).toBeNull();
		expect(fieldProgress(prop, values({ owned: 3 }))).toBeNull();
		expect(fieldProgress(prop, values({ owned: 3, members: 0 }))).toBeNull();
		expect(fieldProgress(prop, values({ owned: 3, members: null }))).toBeNull();
		expect(fieldProgress(prop, values({ owned: 3, members: 'many' }))).toBeNull();
		expect(fieldProgress(prop, values({ owned: null, members: 4 }))).toBeNull();
		expect(fieldProgress(prop, values({ owned: '', members: 4 }))).toBeNull();
	});
});
