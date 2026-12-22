import { beforeAll, describe, it, expect, vi } from 'vitest';

// A value read in a person's own way (dates in their order and zone) is worded with the
// preferences the contract names, not whatever the machine running the test prefers.
const prefs = vi.hoisted(() => ({ values: {} as Record<string, unknown> }));
vi.mock('$lib/preferences.svelte', () => ({
	preferences: { value: (key: string) => prefs.values[key] }
}));

import '$lib/field-types';
import { computedText, fieldText } from '../src/lib/field-types';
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
	beforeAll(() => {
		prefs.values = contract.preferences;
	});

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

describe('what the server worked out, as text', () => {
	const given = (type: string, value: unknown, currency: string | null = null) =>
		({ key: 'k', type, value, currency, approximate: false }) as never;

	it('words each kind of value the way a stored one is worded', () => {
		expect(computedText(given('number', 12))).toBe('12');
		expect(computedText(given('text', 'ab'))).toBe('ab');
		expect(computedText(given('money', 3.5, 'GBP'))).toBe('£3.50');
		expect(computedText(given('boolean', true))).toBe('yes');
	});

	it('is null when there is no value', () => {
		expect(computedText(given('number', null))).toBeNull();
	});
});
