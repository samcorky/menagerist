import { describe, expect, it } from 'vitest';
import { itemActivity } from '../src/lib/item-activity';

const now = new Date('2026-12-04T12:00:00Z');

describe('itemActivity', () => {
	it('says an unchanged item was added', () => {
		const at = '2026-12-03T18:00:00Z';
		expect(itemActivity({ created_at: at, updated_at: at }, now)).toBe('Added about 18 hours ago');
	});

	it('says a changed item was updated, and when', () => {
		expect(
			itemActivity({ created_at: '2026-11-01T00:00:00Z', updated_at: '2026-11-20T12:00:00Z' }, now)
		).toBe('Updated 14 days ago');
	});

	it('reads naturally for something that has just happened', () => {
		const at = now.toISOString();
		expect(itemActivity({ created_at: at, updated_at: at }, now)).toBe('Added just now');
	});

	it("tells the person's own last work from a later change made for them", () => {
		expect(
			itemActivity(
				{
					created_at: '2026-11-01T00:00:00Z',
					edited_at: '2026-11-20T12:00:00Z',
					updated_at: '2026-12-04T11:00:00Z'
				},
				now
			)
		).toBe('Updated 14 days ago');
	});
});
