import { describe, expect, it } from 'vitest';
import { withSubject } from '$lib/query/builder';
import { parseQuery } from '$lib/query/codec';
import { describeCondition } from '$lib/query/summary';

const lookup = {} as Parameters<typeof describeCondition>[1];

describe('the required-fields condition', () => {
	it('is added by choosing Required fields as the subject', () => {
		const next = withSubject({ kind: 'favourite', value: true }, 'required', {} as never);
		expect(next).toEqual({ kind: 'required', mode: 'missing' });
	});

	it('survives the codec, and refuses a stray key or a mode it does not know', () => {
		const wrap = (c: object) => ({ v: 1, where: { op: 'and', children: [c] }, sort: [] });
		const ok = parseQuery(wrap({ kind: 'required', mode: 'missing' }));
		expect(ok?.where?.children).toEqual([{ kind: 'required', mode: 'missing' }]);
		expect(parseQuery(wrap({ kind: 'required', mode: 'has' }))).toBeNull();
		expect(parseQuery(wrap({ kind: 'required', mode: 'missing', extra: 1 }))).toBeNull();
	});

	it('reads as a sentence', () => {
		expect(describeCondition({ kind: 'required', mode: 'missing' }, lookup)).toBe(
			'A required field is not filled in'
		);
	});
});
