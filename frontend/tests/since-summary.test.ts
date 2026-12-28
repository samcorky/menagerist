import { describe, expect, it } from 'vitest';
import type { ChangeCountResponse } from '../src/lib/api/client';
import { changeText, summaryLines } from '../src/lib/since-summary';

const count = (over: Partial<ChangeCountResponse>): ChangeCountResponse => ({
	action: 'updated',
	cause: 'enrichment',
	via_token: false,
	items: 12,
	...over
});

describe('what a count says', () => {
	it.each([
		[{ action: 'created', cause: 'import', items: 3 }, '3 items imported'],
		[{}, '12 items enriched'],
		[{ items: 1 }, '1 item enriched'],
		[{ cause: 'import' }, '12 items changed by an import'],
		[{ action: 'deleted', cause: 'bulk', items: 2 }, '2 items deleted in bulk'],
		[{ action: 'restored', cause: 'system', items: 1 }, '1 item restored by the system'],
		[
			{ action: 'created', cause: 'import', via_token: true },
			'12 items added with an access token'
		],
		[{ cause: 'edit', items: 1 }, '1 item changed by you'],
		[{ items: 1234 }, `${(1234).toLocaleString()} items enriched`]
	] as [Partial<ChangeCountResponse>, string][])('%j reads %s', (over, text) => {
		expect(changeText(count(over))).toBe(text);
	});
});

describe('the summary lines', () => {
	it('has nothing to say when nothing happened', () => {
		expect(summaryLines([], 0, 0, null)).toEqual([]);
		expect(summaryLines([count({ items: 0 })], 0, 0, null)).toEqual([]);
	});

	it('lists changes, then what is waiting, then an update', () => {
		const lines = summaryLines(
			[count({}), count({ action: 'created', cause: 'import', items: 3 })],
			4,
			2,
			{ from: '1.0.0', to: '1.1.0' }
		);

		expect(lines.map((l) => l.text)).toEqual([
			'12 items enriched',
			'3 items imported',
			'4 items waiting for you to look at',
			'2 new findings in your collection',
			'Updated to version 1.1.0'
		]);
		expect(lines[0].href).toContain('/items?');
		expect(lines.slice(2).map((l) => l.href)).toEqual(['/sources', '/sources/findings', '/status']);
		expect(new Set(lines.map((l) => l.id)).size).toBe(5);
		expect(summaryLines([], 0, 1, null)[0].text).toBe('1 new finding in your collection');
	});

	it('says what the scheduled check filled in by itself, each run linked', () => {
		const lines = summaryLines([], 0, 0, null, [
			{ id: 'r1', filled: 8, fields_written: 12 },
			{ id: 'r2', filled: 1, fields_written: 1 }
		]);

		expect(lines).toEqual([
			{
				id: 'filled:r1',
				text: 'Filled in 12 details on 8 items overnight',
				href: '/sources/runs/r1'
			},
			{ id: 'filled:r2', text: 'Filled in 1 detail on 1 item overnight', href: '/sources/runs/r2' }
		]);
	});
});
