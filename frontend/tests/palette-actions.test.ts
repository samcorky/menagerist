import { describe, expect, it } from 'vitest';
import type { Permission } from '$lib/auth';
import {
	ACTIONS,
	actionScore,
	matchActions,
	needsConfirmation,
	type ActionId
} from '$lib/palette-actions';
import { GROUP_CAPS, localScore, paletteLayout } from '$lib/palette-search';

const everything = () => true;
const nothing = () => false;
const ids = (query: string, can: (p: Permission) => boolean = everything): ActionId[] =>
	matchActions(query, can).map((a) => a.id);

describe('matchActions', () => {
	it('finds an action by words anywhere in its name, so "add item" finds "Add an item"', () => {
		expect(ids('add item')).toEqual(['add-item']);
		expect(ids('item add')).toEqual(['add-item']);
	});

	it('finds an action by a keyword', () => {
		expect(ids('logout')).toEqual(['sign-out']);
		expect(ids('log out')).toEqual(['sign-out']);
		expect(ids('dark mode')).toEqual(['theme-dark']);
		expect(ids('hotkeys')).toEqual(['shortcuts']);
	});

	it('ignores case and accents', () => {
		expect(ids('SIGN OUT')).toEqual(['sign-out']);
		expect(ids('Sïgn')).toEqual(['sign-out']);
	});

	it('needs every word of the query, so a stray word finds nothing', () => {
		expect(ids('sign out of everything')).toEqual([]);
		expect(ids('zebra')).toEqual([]);
	});

	it('finds nothing for a blank query', () => {
		expect(ids('')).toEqual([]);
		expect(ids('   ')).toEqual([]);
	});

	it('lists only the actions the person may run', () => {
		expect(ids('new', nothing)).toEqual([]);
		expect(ids('add', nothing)).toEqual([]);
		expect(ids('add', (p) => p === 'graph:item:write')).toEqual(['add-item']);
		expect(ids('add', (p) => p === 'collections:collection:write')).toEqual(['add-collection']);
		// An action with no permission is for everyone who is signed in.
		expect(ids('sign out', nothing)).toEqual(['sign-out']);
		expect(ids('theme', nothing)).toEqual(['theme-light', 'theme-dark', 'theme-system']);
	});

	it('puts the best name match first and keeps the list order among equals', () => {
		expect(ids('use')).toEqual(['theme-light', 'theme-dark', 'theme-system']);
		expect(ids('sign')).toEqual(['sign-out']);
		// "add" starts two names; "new" is only a keyword of both, so list order decides.
		expect(ids('new')).toEqual(['add-item', 'add-collection']);
	});

	it('shows no more than the cap for the group', () => {
		expect(ACTIONS.length).toBeGreaterThan(GROUP_CAPS.actions);
		expect(matchActions('e', everything).length).toBeLessThanOrEqual(GROUP_CAPS.actions);
	});

	it('gives every action a distinct id and a label', () => {
		expect(new Set(ACTIONS.map((a) => a.id)).size).toBe(ACTIONS.length);
		expect(ACTIONS.every((a) => a.label.length > 0)).toBe(true);
	});
});

describe('needsConfirmation', () => {
	it('is true only for signing out, the one action that is hard to take back', () => {
		expect(ACTIONS.filter((a) => needsConfirmation(a.id)).map((a) => a.id)).toEqual(['sign-out']);
	});
});

describe('actionScore', () => {
	it('is half what a page would score, so a command never leads a result as good as it', () => {
		const signOut = ACTIONS.find((a) => a.id === 'sign-out')!;
		expect(actionScore(signOut, 'sign out')).toBe(localScore('Sign out', 'sign out') / 2);
		expect(actionScore(signOut, 'sign out')).toBeLessThan(localScore('Sign out', 'sign out'));
	});
});

describe('where actions sit in the popup', () => {
	it('come after pages, wherever the person is', () => {
		for (const path of ['/', '/items', '/collections', '/settings/preferences']) {
			const { order } = paletteLayout(path);
			expect(order.indexOf('actions')).toBeGreaterThan(order.indexOf('pages'));
		}
	});
});
