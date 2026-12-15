import { describe, expect, it } from 'vitest';
import { applyDraft, withConnectionDepth, withDetails } from '$lib/query/builder';
import { decodeQuery, encodeQuery } from '$lib/query/codec';
import { buildCatalogue, detailCatalogue, summaryLookup } from '$lib/query/fields';
import { describeCondition } from '$lib/query/summary';
import { countConditions } from '$lib/query/tree';
import type { Condition, Query } from '$lib/query/types';
import { mapWarnings } from '$lib/query/warnings';

const boughtFrom = {
	slug: 'bought-from',
	label: 'Bought from',
	reverse_label: null,
	directional: true,
	attributes_schema: {
		type: 'object',
		properties: { price: { title: 'Price paid', type: 'number' } }
	}
};

const price = (value?: number): Condition => ({
	kind: 'field',
	type: 'bought-from',
	key: 'price',
	op: '>',
	...(value === undefined ? {} : { value })
});

const row = (details?: Condition[]): Condition => ({
	kind: 'connection',
	mode: 'exists',
	relationship: 'bought-from',
	...(details ? { details: { op: 'and', children: details } } : {})
});

const query = (condition: Condition): Query => ({
	v: 1,
	where: { op: 'and', children: [condition] },
	sort: []
});

describe('conditions on a connection’s own fields', () => {
	it('survive the address bar', () => {
		const asked = query(row([price(10)]));

		expect(decodeQuery(encodeQuery(asked))).toEqual(asked);
	});

	it('are refused without a connection type or about another type', () => {
		const stray: Condition = { kind: 'field', type: 'film', key: 'year', op: '>', value: 1 };

		expect(decodeQuery(encodeQuery(query(row([stray]))))).toBeNull();
	});

	it('leave out the rows still being filled in', () => {
		const applied = applyDraft(query(row([price(10), price()])), buildCatalogue([]), [boughtFrom]);
		const none = applyDraft(query(row([price()])), buildCatalogue([]), [boughtFrom]);

		expect(applied.query).toEqual(query(row([price(10)])));
		expect(none.query).toEqual(query(row()));
	});

	it('count towards the limit and go when the row reaches further', () => {
		expect(countConditions(query(row([price(10)])))).toBe(2);
		expect(withConnectionDepth(row([price(10)]), 25)).not.toHaveProperty('details');
		expect(withDetails(row([price(10)]), [])).toEqual(row());
	});

	it('are described in the connection type’s own words', () => {
		const lookup = summaryLookup(buildCatalogue([]), undefined, {
			relationship: () => boughtFrom,
			relationshipType: () => boughtFrom
		});

		expect(describeCondition(row([price(10)]), lookup)).toContain(
			'with Price paid is more than 10'
		);
		expect(detailCatalogue(boughtFrom).fields.map((f) => f.key)).toEqual(['price']);
	});

	it('put a warning about one on the connection’s row', () => {
		const marks = mapWarnings([{ path: 'where.children[0].details.children[0]' }]);

		expect([...marks.conditions]).toEqual(['0']);
	});
});
