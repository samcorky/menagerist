import { describe, expect, it } from 'vitest';
import contract from '$shared/contracts/sizes.json';
import { formatSize } from '$lib/format-size';

// The CLI writes sizes the same way: backend/tests/platform/test_cli_output.py.
describe('sizes contract', () => {
	it.each(contract.cases)('$bytes bytes reads as "$shown"', ({ bytes, shown }) => {
		expect(formatSize(bytes)).toBe(shown);
	});
});
