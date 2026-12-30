import { describe, expect, it } from 'vitest';
import {
	isLocked,
	lastSignIn,
	lockEnds,
	lockRows,
	lockedLabel,
	renameDecision
} from '../src/lib/users';
import { formatTime } from '../src/lib/format-date';
import { DISPLAY_NAME_MAX_LENGTH, DISPLAY_NAME_MESSAGE } from '../src/lib/auth';

const now = new Date('2026-10-11T12:00:00Z');

describe('isLocked', () => {
	it('is true only while the lockout is in the future', () => {
		expect(isLocked('2026-10-11T12:10:00Z', now)).toBe(true);
		expect(isLocked('2026-10-11T11:59:00Z', now)).toBe(false);
		expect(isLocked(null, now)).toBe(false);
		expect(isLocked(undefined, now)).toBe(false);
		expect(isLocked('nonsense', now)).toBe(false);
	});
});

describe('lockedLabel', () => {
	it('names the time the lock ends', () => {
		expect(lockedLabel('2026-10-11T12:10:00Z')).toMatch(/^Locked until \d/);
		expect(lockedLabel('nonsense')).toBe('Locked');
	});
});

describe('lastSignIn', () => {
	it('says Never when there is no sign-in', () => {
		expect(lastSignIn(null, now)).toEqual({ text: 'Never' });
		expect(lastSignIn(undefined, now)).toEqual({ text: 'Never' });
		expect(lastSignIn('nonsense', now)).toEqual({ text: 'Never' });
	});

	it('gives a relative time with the full date as a title', () => {
		const result = lastSignIn('2026-10-11T09:00:00Z', now);
		expect(result.text).toBe('about 3 hours ago');
		expect(result.title).toBeTruthy();
		expect(lastSignIn('2026-10-11T11:59:50Z', now).text).toBe('just now');
	});
});

describe('renameDecision', () => {
	it('does nothing when the trimmed name is unchanged', () => {
		expect(renameDecision('Ada', '  Ada ')).toEqual({ kind: 'unchanged' });
	});

	it('rejects a blank or over-long name', () => {
		expect(renameDecision('Ada', '   ')).toEqual({
			kind: 'problem',
			message: DISPLAY_NAME_MESSAGE
		});
		expect(renameDecision('Ada', 'x'.repeat(DISPLAY_NAME_MAX_LENGTH + 1))).toMatchObject({
			kind: 'problem'
		});
	});

	it('returns the trimmed name to save', () => {
		expect(renameDecision('Ada', '  Grace ')).toEqual({ kind: 'save', name: 'Grace' });
	});
});

describe('lockEnds', () => {
	it('names one time, or the first and last when they differ', () => {
		const first = '2026-10-11T12:05:00Z';
		const last = '2026-10-11T12:20:00Z';
		expect(lockEnds({ count: 1, first_ends_at: first, last_ends_at: first })).toBe(
			`Ends at ${formatTime(first)}`
		);
		expect(lockEnds({ count: 2, first_ends_at: first, last_ends_at: last })).toBe(
			`Ends between ${formatTime(first)} and ${formatTime(last)}`
		);
		expect(lockEnds({ count: 0 })).toBe('');
	});
});

describe('lockRows', () => {
	it('lists only the kinds locked now, singular or plural, in a fixed order', () => {
		const at = '2026-10-11T12:05:00Z';
		const rows = lockRows({
			unknown_names: { count: 0 },
			addresses: { count: 1, first_ends_at: at, last_ends_at: at },
			browsers: { count: 3, first_ends_at: at, last_ends_at: at }
		});
		expect(rows.map((row) => row.label)).toEqual(['1 client address', '3 remembered browsers']);
		expect(rows[0].ends).toBe(`Ends at ${formatTime(at)}`);
		expect(
			lockRows({ unknown_names: { count: 2 }, addresses: { count: 0 }, browsers: { count: 0 } })[0]
				.label
		).toBe('2 sign-in names matching no account');
	});
});
