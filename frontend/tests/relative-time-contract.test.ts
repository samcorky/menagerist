import { describe, expect, it } from 'vitest';
import contract from '$shared/contracts/relative-time.json';
import { describeExpiry, expiresSoon } from '$lib/api-tokens';
import { formatRelativeTime } from '$lib/format-date';

// The CLI words times the same way: backend/tests/platform/test_relative_time_contract.py.
describe('relative-time contract', () => {
	const now = new Date(contract.now);

	it.each(contract.past)('$value reads as "$expected"', ({ value, expected }) => {
		expect(formatRelativeTime(value, now)).toBe(expected);
	});

	it.each(contract.expiry)('$expires_at reads as "$expected"', ({ expires_at, expected, soon }) => {
		expect(describeExpiry(expires_at, now)).toBe(expected);
		expect(expiresSoon(expires_at, now)).toBe(soon);
	});
});
