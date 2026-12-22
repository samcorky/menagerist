import { describe, it, expect } from 'vitest';
import contract from '$shared/contracts/expression-functions.json';
import {
	FUNCTIONS,
	connectedGiving,
	readableTypes,
	describe as describeDraft,
	emptyCall,
	emptyLiteral,
	fieldOptions,
	fits,
	fromExpression,
	functionNamed,
	functionsGiving,
	renameFields,
	renameFormulaFields,
	isComplete,
	toExpression,
	typeOf,
	typeOfKind,
	withFunction,
	type Draft,
	type FieldOption
} from '../src/lib/expression';

const fields: FieldOption[] = [
	{ key: 'born', label: 'Born', type: 'partialdate' },
	{ key: 'met', label: 'Met on', type: 'date' },
	{ key: 'size', label: 'Size', type: 'number' }
];
const age: Draft = { op: 'call', fn: 'age', args: [{ op: 'field', key: 'born' }] };

describe('the functions on offer', () => {
	it('each has a phrase with a place for every parameter', () => {
		for (const fn of FUNCTIONS) {
			fn.params.forEach((_, i) => expect(fn.phrase).toContain(`{${i}}`));
		}
		expect(FUNCTIONS.length).toBe(contract.functions.length);
	});

	it('are found by name, and by what they give', () => {
		expect(functionNamed('age')?.label).toBe('Age in years');
		expect(functionNamed('nope')).toBeUndefined();
		expect(functionsGiving('boolean').map((f) => f.name)).toEqual(['is_anniversary_today']);
		expect(functionsGiving(null)).toHaveLength(FUNCTIONS.length);
		// A date goes where part of one is asked, so a function giving a date would fit.
		expect(fits('partialdate', 'date')).toBe(true);
		expect(fits('date', 'partialdate')).toBe(false);
	});
});

describe('field kinds', () => {
	it('give the type an expression reads, or none', () => {
		expect(typeOfKind('partialdate')).toBe('partialdate');
		expect(typeOfKind('choice')).toBe('text');
		expect(typeOfKind('rating')).toBeNull();
		expect(typeOfKind('location')).toBeNull();
	});

	it('are listed with the type each gives, leaving out ones that cannot be read and itself', () => {
		const listed = fieldOptions(
			[
				{ key: 'born', label: 'Born', kind: 'partialdate' },
				{ key: 'stars', label: 'Stars', kind: 'rating' },
				{ key: 'age', label: 'Age', kind: 'computed', config: { draft: age } },
				{ key: 'blank', label: '', kind: 'computed', config: {} },
				{ key: 'place', label: 'Place', kind: 'location' },
				{ key: 'plain', label: '', kind: 'text' }
			],
			'blank'
		);

		expect(listed).toEqual([
			{ key: 'born', label: 'Born', type: 'partialdate' },
			{ key: 'age', label: 'Age', type: 'number' },
			{ key: 'plain', label: 'plain', type: 'text' }
		]);
	});
});

describe('a draft', () => {
	it('gives the type of its root', () => {
		expect(typeOf(age, fields)).toBe('number');
		expect(typeOf({ op: 'field', key: 'met' }, fields)).toBe('date');
		expect(typeOf({ op: 'field', key: 'gone' }, fields)).toBeNull();
		expect(typeOf({ op: 'call', fn: 'nope', args: [] }, fields)).toBeNull();
		expect(typeOf(emptyLiteral('text'), fields)).toBe('text');
		expect(typeOf(null, fields)).toBeNull();
	});

	it('is complete only when every place is filled with something that fits', () => {
		expect(isComplete(age, fields)).toBe(true);
		expect(isComplete(null, fields)).toBe(false);
		expect(isComplete(emptyCall(functionNamed('age')!), fields)).toBe(false);
		expect(isComplete({ op: 'field', key: 'gone' }, fields)).toBe(false);
		expect(isComplete({ op: 'call', fn: 'nope', args: [] }, fields)).toBe(false);
		expect(isComplete({ op: 'call', fn: 'age', args: [] }, fields)).toBe(false);
		// A number where a date is asked does not fit.
		expect(
			isComplete({ op: 'call', fn: 'age', args: [{ op: 'field', key: 'size' }] }, fields)
		).toBe(false);
		// A date does.
		expect(isComplete({ op: 'call', fn: 'age', args: [{ op: 'field', key: 'met' }] }, fields)).toBe(
			true
		);
	});

	it.each([
		[{ op: 'literal', type: 'number', value: 2 }, true],
		[{ op: 'literal', type: 'number', value: NaN }, false],
		[{ op: 'literal', type: 'number', value: '2' }, false],
		[{ op: 'literal', type: 'boolean', value: false }, true],
		[{ op: 'literal', type: 'boolean', value: 'no' }, false],
		[{ op: 'literal', type: 'text', value: '' }, true],
		[{ op: 'literal', type: 'text', value: 5 }, false],
		[{ op: 'literal', type: 'date', value: '2026-02-03' }, true],
		[{ op: 'literal', type: 'date', value: '2026-02' }, false],
		[{ op: 'literal', type: 'partialdate', value: '2026' }, true],
		[{ op: 'literal', type: 'partialdate', value: '2026-02' }, true],
		[{ op: 'literal', type: 'partialdate', value: '2026-13' }, false],
		[{ op: 'literal', type: 'partialdate', value: '' }, false]
	] as [Draft, boolean][])('knows whether the value typed in is filled: %j', (draft, filled) => {
		expect(isComplete(draft, fields)).toBe(filled);
	});

	it('starts a typed value with a sensible blank, and none for money', () => {
		expect(emptyLiteral('number')).toEqual({ op: 'literal', type: 'number', value: 0 });
		expect(emptyLiteral('boolean')).toEqual({ op: 'literal', type: 'boolean', value: false });
		expect(emptyLiteral('date')).toEqual({ op: 'literal', type: 'date', value: '' });
		expect(emptyLiteral('money')).toBeNull();
	});

	it('is described as a sentence', () => {
		expect(describeDraft(age, fields)).toBe('the age in years from Born');
		const sum: Draft = {
			op: 'call',
			fn: 'add',
			args: [age, { op: 'literal', type: 'number', value: 1 }]
		};
		expect(describeDraft(sum, fields)).toBe('the age in years from Born plus 1');
		expect(describeDraft(null, fields)).toBe('…');
		expect(describeDraft({ op: 'call', fn: 'nope', args: [] }, fields)).toBe('…');
		expect(describeDraft({ op: 'field', key: 'gone' }, fields)).toBe('…');
		expect(describeDraft({ op: 'literal', type: 'text', value: 'x' }, fields)).toBe('“x”');
		expect(describeDraft({ op: 'literal', type: 'boolean', value: true }, fields)).toBe('yes');
		expect(describeDraft({ op: 'literal', type: 'boolean', value: false }, fields)).toBe('no');
		expect(describeDraft({ op: 'literal', type: 'date', value: '' }, fields)).toBe('…');
	});
});

describe('the stored tree', () => {
	it('is the draft when it is finished, and nothing while it is not', () => {
		expect(toExpression(age, fields)).toEqual({
			v: 1,
			expr: { op: 'call', fn: 'age', args: [{ op: 'field', key: 'born' }] }
		});
		expect(toExpression(emptyCall(functionNamed('age')!), fields)).toBeNull();
	});

	it('round trips through a draft, with every part kind', () => {
		const draft: Draft = {
			op: 'call',
			fn: 'add',
			args: [age, { op: 'literal', type: 'number', value: 1.5 }]
		};
		expect(fromExpression(toExpression(draft, fields))).toEqual(draft);
	});

	it('reads anything it does not know as an empty place', () => {
		expect(fromExpression(null)).toBeNull();
		expect(fromExpression({ v: 2, expr: {} })).toBeNull();
		expect(fromExpression('x')).toBeNull();
		expect(fromExpression({ v: 1, expr: 'x' })).toBeNull();
		expect(fromExpression({ v: 1, expr: { op: 'other' } })).toBeNull();
		expect(fromExpression({ v: 1, expr: { op: 'literal', type: 'nope', value: 1 } })).toBeNull();
		expect(fromExpression({ v: 1, expr: { op: 'literal', type: 'text', value: [] } })).toBeNull();
		expect(fromExpression({ v: 1, expr: { op: 'call', fn: 'age' } })).toEqual({
			op: 'call',
			fn: 'age',
			args: []
		});
	});
});

describe('changing a function', () => {
	const add = {
		op: 'call',
		fn: 'add',
		args: [
			{ op: 'field', key: 'size' },
			{ op: 'literal', type: 'number', value: 3 }
		]
	} as Extract<NonNullable<Draft>, { op: 'call' }>;

	it('keeps the arguments that still fit', () => {
		expect(withFunction(add, functionNamed('multiply')!, fields)).toEqual({
			...add,
			fn: 'multiply'
		});
	});

	it('empties the ones that do not, and the ones it has no place for', () => {
		const changed = withFunction(add, functionNamed('age')!, fields);
		expect(changed).toEqual({ op: 'call', fn: 'age', args: [null] });
		const wider = withFunction(
			{ op: 'call', fn: 'age', args: [{ op: 'field', key: 'born' }] },
			functionNamed('days_between')!,
			fields
		);
		expect(wider).toEqual({ op: 'call', fn: 'days_between', args: [null, null] });
	});
});

describe('a new field whose key is settled on save', () => {
	const renamed = new Map([['tmp-1', 'born']]);
	const draft: Draft = {
		op: 'call',
		fn: 'add',
		args: [
			{ op: 'call', fn: 'age', args: [{ op: 'field', key: 'tmp-1' }] },
			{ op: 'literal', type: 'number', value: 1 }
		]
	};

	it('has the fields a formula reads renamed, inside calls and out', () => {
		expect(renameFields(draft, renamed)).toEqual({
			op: 'call',
			fn: 'add',
			args: [
				{ op: 'call', fn: 'age', args: [{ op: 'field', key: 'born' }] },
				{ op: 'literal', type: 'number', value: 1 }
			]
		});
		expect(renameFields(null, renamed)).toBeNull();
		expect(renameFields({ op: 'field', key: 'other' }, renamed)).toEqual({
			op: 'field',
			key: 'other'
		});
	});

	it('is written, tree and all, with the new keys', () => {
		const field = {
			kind: 'computed',
			config: { draft, expression: { v: 1, expr: 'stale' }, result: 'number' }
		};
		const changed = renameFormulaFields(field, renamed);
		expect(JSON.stringify(changed.config?.expression)).toContain('"key":"born"');
		expect(JSON.stringify(changed.config?.expression)).not.toContain('tmp-1');
		expect(changed.config?.result).toBe('number');
	});

	it('leaves an unfinished formula, another kind and an empty rename alone', () => {
		const unfinished = { kind: 'computed', config: { draft, expression: null } };
		expect(renameFormulaFields(unfinished, renamed).config?.expression).toBeNull();
		const text = { kind: 'text', config: undefined };
		expect(renameFormulaFields(text, renamed)).toBe(text);
		const same = { kind: 'computed', config: { draft } };
		expect(renameFormulaFields(same, new Map())).toBe(same);
		expect(renameFormulaFields({ kind: 'computed' }, renamed)).toEqual({ kind: 'computed' });
	});
});

describe('counting connected items', () => {
	const signed = { op: 'related', fn: 'count', relationship: 'signed', direction: 'in' } as const;
	const relationships = [{ slug: 'signed', label: 'Signed', directional: true }];

	it('gives a number and needs a connection type to be finished', () => {
		expect(typeOf(signed, [])).toBe('number');
		expect(isComplete(signed, [])).toBe(true);
		expect(isComplete({ ...signed, relationship: '' }, [])).toBe(false);
	});

	it('is the tree the server stores, and reads back', () => {
		const stored = toExpression(signed, []);
		expect(stored).toEqual({
			v: 1,
			expr: { op: 'related', fn: 'count', relationship: 'signed', direction: 'in' }
		});
		expect(fromExpression(stored)).toEqual(signed);
		expect(
			fromExpression({
				v: 1,
				expr: { op: 'related', fn: 'count', relationship: 'x', direction: 'up' }
			})
		).toBeNull();
	});

	it('is described in words, with the connection type named', () => {
		expect(describeDraft(signed, [], relationships)).toBe(
			'the number of Signed connections of this item, coming in to this item'
		);
		expect(describeDraft(signed, [])).toContain('…');
	});

	it('is renamed past, and counted as a number by a field that holds it', () => {
		expect(renameFields(signed, new Map([['a', 'b']]))).toBe(signed);
		const fields = fieldOptions([
			{ key: 'count', label: 'Count', kind: 'computed', config: { draft: signed } }
		]);
		expect(fields).toEqual([{ key: 'count', label: 'Count', type: 'number' }]);
	});
});

describe('the figures a progress field reads', () => {
	it('follow the fields when a new field is given its key on save', () => {
		const renamed = new Map([['field-1', 'planned']]);
		const bar = { kind: 'progress', config: { done: 'field-1', total: 'members' } };

		expect(renameFormulaFields(bar, renamed).config).toEqual({
			done: 'planned',
			total: 'members'
		});
		expect(renameFormulaFields(bar, new Map([['other', 'x']]))).toEqual(bar);
		expect(renameFormulaFields({ kind: 'number' }, renamed)).toEqual({ kind: 'number' });
	});
});

describe('a filter on connected items', () => {
	const where = {
		op: 'and',
		children: [{ kind: 'field', field_kind: 'choice', key: 'status', op: '!=', value: 'Wanted' }]
	};

	it('is kept when a formula is read and written back, for a count and for a total', () => {
		const count = { op: 'related', fn: 'count', relationship: 'part-of', direction: 'in', where };
		const total = {
			op: 'related',
			fn: 'sum',
			relationship: 'part-of',
			direction: 'in',
			on: 'item',
			key: 'price',
			result: 'number',
			where
		};

		for (const step of [count, total]) {
			const stored = { v: 1, expr: step };
			expect(toExpression(fromExpression(stored), [])).toEqual(stored);
		}
	});

	it('is mentioned in the words for what the formula works out', () => {
		const step = {
			op: 'related',
			fn: 'count',
			relationship: 'part-of',
			direction: 'in',
			where
		} as const;
		const relationships = [{ slug: 'part-of', label: 'Part of', directional: true }];

		expect(describeDraft(step, [], relationships)).toBe(
			'the number of Part of connections of this item, coming in to this item, only some of them'
		);
		expect(describeDraft({ ...step, where: undefined }, [], relationships)).not.toContain('only');
	});

	it('is left out when there is none, or it is not an object', () => {
		const step = { op: 'related', fn: 'count', relationship: 'part-of', direction: 'in' };

		expect(toExpression(fromExpression({ v: 1, expr: { ...step, where: 'x' } }), [])).toEqual({
			v: 1,
			expr: step
		});
		expect(toExpression(fromExpression({ v: 1, expr: { ...step, where: [1] } }), [])).toEqual({
			v: 1,
			expr: step
		});
	});
});

describe('reading a field of connected items', () => {
	const average = {
		op: 'related',
		fn: 'avg',
		relationship: 'signed',
		direction: 'any',
		on: 'connection',
		key: 'rating',
		result: 'number'
	} as const;
	const readable = [
		{ key: 'rating', label: 'Rating (Poster)', on: 'connection', type: 'number' }
	] as const;

	it('gives the type of the field it reads, and needs one to be finished', () => {
		expect(typeOf(average, [])).toBe('number');
		expect(typeOf({ ...average, key: '', result: undefined }, [])).toBeNull();
		expect(isComplete(average, [])).toBe(true);
		expect(isComplete({ ...average, key: '', result: undefined }, [])).toBe(false);
	});

	it('is the tree the server stores, and reads back', () => {
		const stored = toExpression(average, []);
		expect(stored).toEqual({ v: 1, expr: average });
		expect(fromExpression(stored)).toEqual(average);
		const onItems = { ...average, on: 'item' } as const;
		expect(fromExpression({ v: 1, expr: { ...average, on: 'anywhere' } })).toEqual(onItems);
		expect(fromExpression({ v: 1, expr: { ...average, key: 4 } })).toBeNull();
		expect(fromExpression({ v: 1, expr: { ...average, fn: 'median' } })).toBeNull();
		expect(fromExpression({ v: 1, expr: { ...average, direction: 'up' } })).toBeNull();
	});

	it('is described with the field and where it is read', () => {
		const words = describeDraft(
			average,
			[],
			[{ slug: 'signed', label: 'Signed', directional: false }],
			[...readable]
		);
		expect(words).toBe(
			'the average of Rating (Poster) on the connections of Signed connections of this item, either way'
		);
		expect(describeDraft({ ...average, on: 'item' }, [])).toContain('the items at the other end');
	});

	it('offers a total or average for a number, and a lowest or highest for a date too', () => {
		expect(readableTypes('count')).toEqual([]);
		expect(readableTypes('sum')).toEqual(['number']);
		expect(readableTypes('max')).toEqual(['number', 'date']);
		expect(connectedGiving('number').map((c) => c.related)).toEqual([
			'count',
			'sum',
			'avg',
			'min',
			'max'
		]);
		expect(connectedGiving('date').map((c) => c.related)).toEqual(['min', 'max']);
		expect(connectedGiving('text')).toEqual([]);
		expect(connectedGiving(null)).toHaveLength(5);
	});
});
