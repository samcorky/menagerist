// Server-renders ItemTypeBadge: the type's icon in its colour, its name, and its parent for a reader.
import { describe, expect, it } from 'vitest';
import { render } from 'svelte/server';
import ItemTypeBadge from '$lib/components/item-type-badge.svelte';
import type { TypeLook } from '$lib/item-type-look';

const signature: TypeLook = {
	label: 'Signature',
	icon: 'pen-line',
	colour: 'violet',
	parentLabel: null
};
const html = (look: TypeLook | null, compact = false) =>
	render(ItemTypeBadge, { props: { look, compact } }).body;

describe('ItemTypeBadge', () => {
	it("shows the type's icon in its colour beside its name", () => {
		const out = html(signature);
		expect(out).toContain('data-colour="violet"');
		expect(out).toContain('data-icon="pen-line"');
		expect(out).toContain('Signature');
	});

	it("tells a screen reader a subtype's parent, and shows the path on hover", () => {
		const out = html({ ...signature, label: 'Actor', parentLabel: 'Person' });
		expect(out).toContain('a subtype of Person');
		expect(out).toContain('title="Person › Actor"');
	});

	it('keeps the name for a screen reader when only the icon shows on a phone', () => {
		expect(html(signature, true)).toMatch(/class="[^"]*max-sm:sr-only[^"]*"[^>]*>Signature/);
	});

	it('shows nothing for an item with no type', () => {
		expect(html(null)).not.toContain('item-type-badge');
	});
});
