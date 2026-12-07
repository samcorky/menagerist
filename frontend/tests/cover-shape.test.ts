import { describe, expect, it } from 'vitest';
import { holdShape, rememberShape, shapeOf } from '$lib/cover-shape';

describe('cover shape', () => {
	it("remembers a picture's shape for the item it was shown for", () => {
		rememberShape('a', 200, 300);
		expect(shapeOf('a')).toBeCloseTo(2 / 3);
		expect(holdShape('a')).toBe('aspect-ratio: 0.6667');
	});

	it('knows nothing of an item whose picture was not seen, or had no size', () => {
		expect(shapeOf('never')).toBeNull();
		expect(holdShape('never')).toBeUndefined();
		rememberShape('empty', 0, 0);
		rememberShape('flat', 100, 0);
		expect(shapeOf('empty')).toBeNull();
		expect(shapeOf('flat')).toBeNull();
	});

	it('keeps the latest shape, and lets the oldest go after a few hundred', () => {
		rememberShape('first', 1, 1);
		rememberShape('first', 2, 1);
		expect(shapeOf('first')).toBe(2);
		for (let i = 0; i < 400; i++) rememberShape(`n${i}`, 1, 2);
		expect(shapeOf('first')).toBeNull();
		expect(shapeOf('n399')).toBe(0.5);
	});
});
