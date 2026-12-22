import { describe, it, expect } from 'vitest';
import '$lib/field-types';
import { fieldText } from '../src/lib/field-types';
import { allCores } from '../src/lib/field-types/core';
import { propertyFromField } from '../src/lib/field-types/registry';
import type { EditorField } from '../src/lib/schema-types';
import type { JsonSchemaProperty } from '../src/lib/schema-types';
import contract from '../../shared/contracts/field-text.json';

const propOf = (kind: string): JsonSchemaProperty =>
	propertyFromField({
		key: 'f',
		label: 'F',
		kind: kind as EditorField['kind'],
		required: false,
		options: ['CD', 'Tape', 'Owned'],
		subFields: []
	});

describe('a field value as plain text (shared/contracts/field-text.json)', () => {
	it.each(contract.cases)('words a $kind value $value as $text', ({ kind, value, text }) => {
		expect(fieldText(propOf(kind), value)).toBe(text);
	});

	it('settles every kind: it has cases, or is listed as having no text, and not both', () => {
		const withCases = new Set(contract.cases.map((c) => c.kind));
		const without = new Set(contract.no_text.map((c) => c.kind));
		for (const { kind } of allCores()) {
			expect(withCases.has(kind) !== without.has(kind), `${kind} must be settled once`).toBe(true);
		}
		for (const kind of [...withCases, ...without]) {
			expect(
				allCores().some((c) => c.kind === kind),
				`${kind} is not a field kind`
			).toBe(true);
		}
	});
});

describe('fieldText for values no kind words', () => {
	const prop = (shape: object): JsonSchemaProperty =>
		({ title: 'F', ...shape }) as JsonSchemaProperty;

	it('is the value as it is for words, numbers and lists of them', () => {
		expect(fieldText(prop({ type: 'string' }), 'Hello')).toBe('Hello');
		expect(fieldText(prop({ type: 'array', items: { type: 'string' } }), ['a', 'b'])).toBe('a, b');
	});

	it('is null when there is nothing to say, or the value is not text-shaped', () => {
		expect(fieldText(prop({ type: 'string' }), '')).toBeNull();
		expect(fieldText(prop({ type: 'string' }), null)).toBeNull();
		expect(fieldText(prop({ type: 'array', items: { type: 'string' } }), [])).toBeNull();
		expect(fieldText(prop({ type: 'object' }), { a: 1 })).toBeNull();
		expect(fieldText(propOf('rating'), 'x')).toBeNull();
	});
});
