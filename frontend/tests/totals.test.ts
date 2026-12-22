import { describe, expect, it } from 'vitest';
import { buildCatalogue } from '$lib/query/fields';
import {
	automaticTotals,
	breakdownOf,
	collectionTotalsQuery,
	describeTotal,
	formatMoney,
	formatResult,
	ITEMS_KIND,
	functionsFor,
	measureOf,
	measuredTotals,
	progressParts,
	shownTotals,
	splitsOf,
	totalChoices,
	totalField,
	totalKey,
	type Total
} from '$lib/totals';
import { chosenFromSetting } from '$lib/home-totals';

const money = (preset?: string) => ({
	type: 'object',
	title: 'Price',
	'x-menagerist': { kind: 'money', ...(preset ? { origin: { preset } } : {}) }
});
const num = (title: string) => ({ type: 'number', title });

const catalogue = buildCatalogue([
	{
		slug: 'film',
		label: 'Film',
		attributes_schema: {
			type: 'object',
			properties: {
				price: money(),
				paid: money(),
				budget: money(),
				cost: money(),
				runtime: num('Runtime'),
				score: num('Score'),
				extra: num('Extra'),
				old: { type: 'number', 'x-menagerist': { archived: true } }
			}
		}
	},
	{
		slug: 'documentary',
		label: 'Documentary',
		parent: 'film',
		effective_schema: {
			type: 'object',
			properties: { price: money(), paid: money(), budget: money(), cost: money() }
		},
		attributes_schema: { type: 'object', properties: {} }
	},
	{
		slug: 'book',
		label: 'Book',
		attributes_schema: { type: 'object', properties: { cost: money('p1'), pages: num('Pages') } }
	}
]);

describe('automaticTotals', () => {
	it('adds up at most three money fields and averages at most two number fields', () => {
		const totals = automaticTotals(catalogue, ['film']);

		expect(totals).toEqual([
			{ fn: 'sum', type: 'film', key: 'price' },
			{ fn: 'sum', type: 'film', key: 'paid' },
			{ fn: 'sum', type: 'film', key: 'budget' },
			{ fn: 'avg', type: 'film', key: 'runtime' },
			{ fn: 'avg', type: 'film', key: 'score' }
		]);
	});

	it('reads a subtype through its parent and never twice', () => {
		const totals = automaticTotals(catalogue, ['documentary']);

		expect(totals.map((t) => t.type)).toEqual(['film', 'film', 'film', 'film', 'film']);
	});

	it('uses the saved field so one total covers every type', () => {
		expect(automaticTotals(catalogue, ['book'])).toEqual([
			{ fn: 'sum', origin: 'p1' },
			{ fn: 'avg', type: 'book', key: 'pages' }
		]);
	});

	it('shows nothing for an empty collection or types with nothing to total', () => {
		expect(automaticTotals(catalogue, [])).toEqual([]);
		expect(automaticTotals(catalogue, ['missing'])).toEqual([]);
	});
});

describe('shownTotals', () => {
	it('prefers the person’s choice, even an empty one', () => {
		const auto = [{ fn: 'sum' as const, type: 'film', key: 'price' }];

		expect(shownTotals(null, auto)).toEqual(auto);
		expect(shownTotals(undefined, auto)).toEqual(auto);
		expect(shownTotals([], auto)).toEqual([]);
	});

	it('shows a total saved twice once, in the order first given', () => {
		const price = { fn: 'sum' as const, type: 'film', key: 'price' };
		const score = { fn: 'avg' as const, type: 'film', key: 'score' };

		expect(shownTotals([price, score, { key: 'price', type: 'film', fn: 'sum' }], [])).toEqual([
			price,
			score
		]);
	});
});

describe('totalChoices and functionsFor', () => {
	it('offers each own field that can be totalled, sorted, labelled with its type', () => {
		const labels = totalChoices(catalogue)
			.filter((c) => c.kind !== ITEMS_KIND)
			.map((c) => c.label);

		expect(labels).toContain('Price (Film)');
		expect(labels).toContain('Pages (Book)');
		expect(labels).not.toContain('Price (Documentary)');
		expect(labels).toEqual([...labels].sort((a, b) => a.localeCompare(b, 'en-GB')));
	});

	it('offers only the fields of the types the collection holds, and the parents of subtypes', () => {
		const names = (types: string[]) =>
			totalChoices(catalogue, types)
				.filter((c) => c.kind !== ITEMS_KIND)
				.map((c) => c.label);

		expect(names(['book'])).toEqual(['Pages (Book)', 'Price (Book)']);
		// A subtype's items hold their parent's fields, so those are offered too.
		expect(names(['documentary'])).toContain('Price (Film)');
		expect(names(['documentary'])).not.toContain('Pages (Book)');
		expect(names(['film', 'book'])).toContain('Pages (Book)');
	});

	it('offers only counting items when no type is on the collection', () => {
		expect(totalChoices(catalogue, []).map((c) => c.value)).toEqual([ITEMS_KIND]);
	});

	it('still offers the field of a total that is already chosen, wherever its type is', () => {
		const chosen = [{ fn: 'sum', type: 'film', key: 'price' }] as const;
		const labels = totalChoices(catalogue, ['book'], chosen).map((c) => c.label);

		expect(labels).toContain('Price (Film)');
		expect(labels).not.toContain('Runtime (Film)');
	});

	it('ends with counting items, which needs no field', () => {
		const choices = totalChoices(catalogue);
		const last = choices[choices.length - 1];

		expect(last).toMatchObject({ value: ITEMS_KIND, label: 'Number of items', field: {} });
		expect(functionsFor(ITEMS_KIND)).toEqual(['count']);
		expect(totalChoices(buildCatalogue([], true))).toEqual([last]);
	});

	it('says which functions a kind takes', () => {
		expect(functionsFor('money')).toEqual(['sum', 'avg', 'min', 'max']);
		expect(functionsFor('date')).toEqual(['min', 'max']);
		expect(functionsFor('text')).toEqual([]);
	});
});

describe('describeTotal', () => {
	it('names the function and the field', () => {
		expect(describeTotal({ fn: 'sum', type: 'film', key: 'price' }, catalogue)).toBe('Total price');
		expect(describeTotal({ fn: 'avg', type: 'film', key: 'score' }, catalogue)).toBe(
			'Average score'
		);
		expect(describeTotal({ fn: 'count' }, catalogue)).toBe('Items');
	});

	it('falls back to the key for a field that is gone', () => {
		expect(describeTotal({ fn: 'sum', type: 'film', key: 'gone' }, catalogue)).toBe('Total gone');
	});
});

describe('formatResult', () => {
	it('gives each currency its own value, never added together', () => {
		const shown = formatResult(
			{
				value: null,
				currencies: [
					{ currency: 'GBP', value: 1204.5 },
					{ currency: 'USD', value: 80 }
				]
			},
			undefined
		);

		expect(shown).toEqual([
			{ text: '£1,204.50', currency: 'GBP' },
			{ text: 'US$80.00', currency: 'USD' }
		]);
	});

	it('reads a number, a dash for none, and an unknown currency by its code', () => {
		expect(formatResult({ value: 3.456, currencies: [] }, undefined)).toEqual([{ text: '3.46' }]);
		expect(formatResult({ value: null, currencies: [] }, undefined)).toEqual([{ text: '–' }]);
		expect(formatMoney(5, 'nope')).toBe('5 nope');
	});

	it('reads a rating as a number and a text value as it is', () => {
		const rating = totalField({ fn: 'avg', type: 'film', key: 'score' }, catalogue);

		expect(formatResult({ value: 3.5, currencies: [] }, rating)).toEqual([{ text: '3.5' }]);
		expect(formatResult({ value: '2020-01-05', currencies: [] }, undefined)).toEqual([
			{ text: '2020-01-05' }
		]);
	});
});

describe('collectionTotalsQuery and totalKey', () => {
	it('asks about every item on the collection', () => {
		expect(collectionTotalsQuery('c1')).toEqual({
			v: 1,
			where: { op: 'and', children: [{ kind: 'collection', mode: 'any', in: ['c1'] }] }
		});
	});

	it('keys the same measure the same way', () => {
		expect(totalKey({ fn: 'sum', type: 'film', key: 'price' })).toBe(
			totalKey({ key: 'price', type: 'film', fn: 'sum' })
		);
		expect(totalKey({ fn: 'sum', type: 'film', key: 'price' })).not.toBe(
			totalKey({ fn: 'avg', type: 'film', key: 'price' })
		);
	});

	it('keys a total split by type apart from the same total split by tag or not at all', () => {
		const price = { fn: 'sum', type: 'film', key: 'price' } as const;
		const totals: Total[] = [price, { ...price, by: 'type' }, { ...price, by: 'tag' }];
		const keys = totals.map(totalKey);

		expect(new Set(keys).size).toBe(3);
	});

	it('sends the server the measure without how it is split', () => {
		expect(measureOf({ fn: 'sum', type: 'film', key: 'price', by: 'tag' })).toEqual({
			fn: 'sum',
			type: 'film',
			key: 'price'
		});
	});

	it('gathers the totals for each way of splitting, in the order first chosen', () => {
		const count = { fn: 'count' } as const;
		const price = { fn: 'sum', type: 'film', key: 'price' } as const;

		expect(splitsOf([count, { ...price, by: 'tag' }, { ...count, by: 'type' }])).toEqual([
			{ group: { by: 'tag' }, totals: [{ ...price, by: 'tag' }] },
			{ group: { by: 'type' }, totals: [{ ...count, by: 'type' }] }
		]);
		expect(splitsOf([count, price])).toEqual([]);
	});

	it('splits by part of a location field: the one named, or the one totalled', () => {
		const born = { type: 'person', key: 'born' };
		const count = { fn: 'count', ...born, by: 'country' } as const;
		const price = { fn: 'sum', type: 'film', key: 'price', by: 'city', of: born } as const;

		expect(splitsOf([count, price]).map((split) => split.group)).toEqual([
			{ by: 'field', ...born, part: 'country' },
			{ by: 'field', ...born, part: 'city' }
		]);
		expect(measureOf(price)).toEqual({ fn: 'sum', type: 'film', key: 'price' });
		expect(totalKey(price)).not.toBe(totalKey({ ...price, of: { origin: 'born' } }));
		expect(chosenFromSetting({ automatic: false, measures: [price] })).toEqual([price]);
	});

	it('reads one measure out of each group, and the groups the limit left out', () => {
		const value = (n: number) => ({ value: n, currencies: [] });
		const response = {
			items: 6,
			measures: [],
			warnings: [],
			groups: [
				{ key: 'film', label: 'Film', count: 3, measures: [value(1), value(10)] },
				{ key: null, label: 'Unset', count: 1, measures: [value(2), value(20)] }
			],
			other: { groups: 2, count: 2, measures: [value(3), value(30)] }
		};

		expect(breakdownOf(response, 1)).toEqual({
			rows: [
				{ label: 'Film', measure: value(10) },
				{ label: 'Unset', measure: value(20) }
			],
			other: { groups: 2, measure: value(30) }
		});
		expect(breakdownOf({ ...response, groups: null }, 0)).toBeNull();
		expect(breakdownOf({ ...response, other: null }, 0)?.other).toBeNull();
	});
});

describe('a total of a progress field', () => {
	const sets = buildCatalogue([
		{
			slug: 'set',
			label: 'Set',
			attributes_schema: {
				type: 'object',
				properties: {
					owned: num('Owned'),
					members: num('Members'),
					have: {
						title: 'Have',
						type: 'null',
						'x-menagerist': { kind: 'progress', done: 'owned', total: 'members' }
					}
				}
			}
		}
	]);
	const have: Total = { fn: 'sum', type: 'set', key: 'have' };

	it('can be added as a total, and sums only', () => {
		expect(functionsFor('progress')).toEqual(['sum']);
		expect(totalChoices(sets).some((c) => c.value === 'set/have')).toBe(true);
	});

	it('is asked for as the sum of its two fields', () => {
		const average: Total = { fn: 'avg', type: 'set', key: 'owned' };
		expect(progressParts(have, sets)).toEqual({
			done: { fn: 'sum', type: 'set', key: 'owned' },
			total: { fn: 'sum', type: 'set', key: 'members' }
		});
		expect(measuredTotals([have, average], sets)).toEqual([
			{ fn: 'sum', type: 'set', key: 'owned' },
			{ fn: 'sum', type: 'set', key: 'members' },
			average
		]);
		// A sum of the same field is not asked for twice.
		expect(measuredTotals([have, { fn: 'sum', type: 'set', key: 'owned' }], sets)).toHaveLength(2);
	});

	it('is nothing special for any other total, or a field that is not progress', () => {
		expect(progressParts({ fn: 'sum', type: 'set', key: 'owned' }, sets)).toBeNull();
		expect(progressParts({ fn: 'sum', type: 'set', key: 'gone' }, sets)).toBeNull();
		expect(progressParts({ ...have, on: 'connections' }, sets)).toBeNull();
	});

	it('is named for the field', () => {
		expect(describeTotal(have, sets)).toBe('Have');
	});
});
