import { afterEach, describe, expect, it, vi } from 'vitest';
import { readViewMode, writeViewMode } from '../src/lib/view-mode';

afterEach(() => vi.unstubAllGlobals());

/** A storage that keeps what it is given, or refuses every call. */
function stubStorage(blocked = false) {
	const kept = new Map<string, string>();
	const refuse = () => {
		throw new DOMException('blocked', 'SecurityError');
	};
	vi.stubGlobal('localStorage', {
		getItem: blocked ? refuse : (key: string) => kept.get(key) ?? null,
		setItem: blocked ? refuse : (key: string, value: string) => void kept.set(key, value)
	});
	return kept;
}

describe('view mode', () => {
	it('is the list until a layout is saved', () => {
		stubStorage();
		expect(readViewMode()).toBe('list');
	});

	it('remembers a saved layout, under the key it has always used', () => {
		const kept = stubStorage();
		writeViewMode('grid');
		expect(kept.get('items-view')).toBe('grid');
		expect(readViewMode()).toBe('grid');
		writeViewMode('list');
		expect(readViewMode()).toBe('list');
	});

	it('ignores a stored value it does not know', () => {
		const kept = stubStorage();
		kept.set('items-view', 'masonry');
		expect(readViewMode()).toBe('list');
	});

	it('falls back, without throwing, when storage is blocked', () => {
		stubStorage(true);
		expect(readViewMode()).toBe('list');
		expect(() => writeViewMode('grid')).not.toThrow();
	});
});
