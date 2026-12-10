import { describe, expect, it } from 'vitest';
import {
	animatesNavigation,
	goesUpNext,
	navigationDirection,
	takeGoesUp
} from '$lib/view-transition';

const at = (id: string | null, path = '/x') => ({ route: { id }, url: new URL(`http://x${path}`) });

describe('animatesNavigation', () => {
	it('animates moving between pages', () => {
		expect(
			animatesNavigation({ type: 'link', from: at('/collections'), to: at('/collections/[id]') })
		).toBe(true);
		expect(
			animatesNavigation({ type: 'goto', from: at('/items/[id]'), to: at('/collections') })
		).toBe(true);
	});

	it('animates following a link to another page of the same kind', () => {
		expect(
			animatesNavigation({
				type: 'link',
				from: at('/collections/[id]'),
				to: at('/collections/[id]')
			})
		).toBe(true);
	});

	it('does not animate a page rewriting its own address', () => {
		// The collection page replacing an id with its slug, or writing its filters
		expect(
			animatesNavigation({
				type: 'goto',
				from: at('/collections/[id]'),
				to: at('/collections/[id]')
			})
		).toBe(false);
		expect(animatesNavigation({ type: 'goto', from: at('/items'), to: at('/items') })).toBe(false);
	});

	it('does not animate Back or Forward within the same page', () => {
		expect(
			animatesNavigation({
				type: 'popstate',
				from: at('/items', '/items'),
				to: at('/items', '/items')
			})
		).toBe(false);
		expect(
			animatesNavigation({
				type: 'popstate',
				from: at('/collections/[id]', '/collections/a'),
				to: at('/collections/[id]', '/collections/a')
			})
		).toBe(false);
	});

	it('animates Back or Forward to another address', () => {
		expect(
			animatesNavigation({
				type: 'popstate',
				from: at('/collections/[id]', '/collections/a'),
				to: at('/collections/[id]', '/collections/b')
			})
		).toBe(true);
		expect(
			animatesNavigation({ type: 'popstate', from: at('/items', '/items'), to: at('/', '/') })
		).toBe(true);
	});

	it('animates when either end is unknown', () => {
		expect(animatesNavigation({ type: 'goto', from: null, to: at('/items') })).toBe(true);
		expect(animatesNavigation({ type: 'goto', from: at(null), to: at(null) })).toBe(true);
	});
});

describe('navigationDirection', () => {
	it('moves back when history goes to an earlier entry', () => {
		expect(navigationDirection({ type: 'popstate', delta: -1 })).toBe('back');
	});

	it('moves forward for links, goto and the Forward button', () => {
		expect(navigationDirection({ type: 'link', to: at('/items/[id]', '/items/1') })).toBe(
			'forward'
		);
		expect(navigationDirection({ type: 'goto' })).toBe('forward');
		expect(navigationDirection({ type: 'popstate', delta: 1 })).toBe('forward');
	});

	it('only fades when a link opens a top-level destination', () => {
		for (const path of ['/', '/items', '/collections', '/settings']) {
			expect(navigationDirection({ type: 'link', to: at(null, path) })).toBe('fade');
		}
	});

	it('still slides Back to a top-level destination', () => {
		expect(navigationDirection({ type: 'popstate', delta: -1, to: at(null, '/items') })).toBe(
			'back'
		);
	});
});

describe('a Back the browser or the page makes', () => {
	const from = at('/items/[id]', '/items/1');
	const to = at('/items', '/items');

	it('is not animated again when the browser has already shown it', () => {
		expect(animatesNavigation({ type: 'popstate', from, to, browserAnimated: true })).toBe(false);
		expect(animatesNavigation({ type: 'popstate', from, to, browserAnimated: false })).toBe(true);
		expect(animatesNavigation({ type: 'link', from, to, browserAnimated: true })).toBe(true);
	});

	it('slides back when it goes up to a parent, even one that is a destination', () => {
		expect(navigationDirection({ type: 'goto', from, to }, new Set(['/items']), true)).toBe('back');
	});

	it('is remembered for one page change only', () => {
		goesUpNext();
		expect(takeGoesUp()).toBe(true);
		expect(takeGoesUp()).toBe(false);
	});
});

describe('navigationDirection between peers', () => {
	const peers = new Set(['/items', '/library/item-types', '/library/saved-fields', '/admin/users']);

	it('only fades between two destinations, since they are peers and not steps', () => {
		expect(
			navigationDirection(
				{
					type: 'link',
					from: at(null, '/library/item-types'),
					to: at(null, '/library/saved-fields')
				},
				peers
			)
		).toBe('fade');
		expect(
			navigationDirection(
				{ type: 'link', from: at(null, '/admin/users'), to: at(null, '/library/item-types') },
				peers
			)
		).toBe('fade');
	});

	it('still slides into a page that is not a destination, from one that is', () => {
		expect(
			navigationDirection(
				{ type: 'link', from: at(null, '/library/item-types'), to: at(null, '/items/123') },
				peers
			)
		).toBe('forward');
	});

	it('fades to a destination from a page that is not one', () => {
		expect(
			navigationDirection(
				{ type: 'link', from: at(null, '/items/123'), to: at(null, '/library/item-types') },
				peers
			)
		).toBe('fade');
	});

	it('fades when the start is unknown, and keeps Back as a slide back', () => {
		expect(
			navigationDirection({ type: 'goto', from: null, to: at(null, '/library/item-types') }, peers)
		).toBe('fade');
		expect(
			navigationDirection(
				{
					type: 'popstate',
					delta: -1,
					from: at(null, '/library/item-types'),
					to: at(null, '/library/saved-fields')
				},
				peers
			)
		).toBe('back');
	});
});
