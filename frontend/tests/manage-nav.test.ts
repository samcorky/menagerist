import { describe, expect, it } from 'vitest';
import {
	activeManageHref,
	canSeeAdmin,
	hubTiles,
	mainDestinations,
	isManageRoute,
	manageGroups,
	navigationPeers,
	visibleDestinations,
	type ManagePermissionCheck
} from '$lib/manage-nav';
import { displayMode } from '$lib/display-mode.svelte';
import { changesSources, enrichmentSources } from '$lib/enrichment-sources.svelte';

const none: ManagePermissionCheck = () => false;
const all: ManagePermissionCheck = () => true;
const hrefs = (can: ManagePermissionCheck) =>
	manageGroups(can).flatMap((group) => group.items.map((item) => item.href));
// The administration entries: everything under /admin, plus the instance settings page.
const adminHrefs = (can: ManagePermissionCheck) =>
	hrefs(can).filter((href) => href.startsWith('/admin') || href === '/settings/server');

describe('isManageRoute', () => {
	it.each([
		'/settings',
		'/settings/account',
		'/library/item-types',
		'/admin',
		'/admin/users',
		'/library/recently-deleted',
		'/status'
	])('is true for %s', (path) => expect(isManageRoute(path)).toBe(true));

	it.each(['/', '/items', '/items/abc', '/collections', '/login', '/settingsfoo'])(
		'is false for %s',
		(path) => expect(isManageRoute(path)).toBe(false)
	);

	it('covers every registered entry, so a new one needs no second list', () => {
		const every = manageGroups(() => true).flatMap((group) => group.items);
		for (const item of every) expect(isManageRoute(item.href)).toBe(true);
	});

	// The mobile tab bar highlights from this, and these two sit outside /settings.
	it.each(['/status', '/library/recently-deleted'])('is true for %s, outside /settings', (path) =>
		expect(isManageRoute(path)).toBe(true)
	);
});

describe('hubTiles', () => {
	const titles = (hub: 'settings' | 'admin', can: ManagePermissionCheck) =>
		hubTiles(hub, can).map((tile) => tile.label);

	it('lists the settings hub in sidebar order, with Administration last', () => {
		expect(titles('settings', all)).toEqual([
			'Item types',
			'Connection types',
			'Connections',
			'Saved fields',
			'Examples',
			'Recently deleted',
			'Account',
			'Preferences',
			'Install the app',
			'Status',
			'About',
			'Administration'
		]);
	});

	it('leaves Administration off the settings hub without any admin permission', () => {
		expect(titles('settings', none)).not.toContain('Administration');
	});

	it('lists only the admin pages the account can reach', () => {
		expect(titles('admin', all)).toEqual([
			'Users',
			'Devices',
			'Backups',
			'Scheduled tasks',
			'Admin settings'
		]);
		expect(titles('admin', none)).toEqual([]);
		expect(titles('admin', (p) => p === 'backup:archive:read')).toEqual(['Backups']);
	});

	it('gives every tile the description its card needs', () => {
		for (const tile of [...hubTiles('settings', all), ...hubTiles('admin', all)]) {
			expect(tile.description).toBeTruthy();
		}
	});

	it('never shows a hub page as a tile on itself', () => {
		expect(hubTiles('settings', all).map((t) => t.href)).not.toContain('/settings');
		expect(hubTiles('admin', all).map((t) => t.href)).not.toContain('/admin');
	});
});

describe('canSeeAdmin', () => {
	it('is true with any one admin permission and false with none', () => {
		expect(canSeeAdmin(all)).toBe(true);
		expect(canSeeAdmin(none)).toBe(false);
		expect(canSeeAdmin((p) => p === 'scheduling:job:read')).toBe(true);
	});

	// A permission no admin entry asks for, so holding it alone opens nothing.
	it('checks only the permissions the admin entries actually name', () => {
		expect(canSeeAdmin((p) => p === 'identity:user:create')).toBe(false);
	});
});

describe('Install the app', () => {
	it('is left out once the app is installed', () => {
		displayMode.standalone = true;
		try {
			expect(hrefs(none)).not.toContain('/settings/install');
		} finally {
			displayMode.standalone = false;
		}
		expect(hrefs(none)).toContain('/settings/install');
	});
});

describe('manageGroups', () => {
	it('groups the always-available sections as Library, Account and System', () => {
		const groups = manageGroups(none);
		expect(groups.map((g) => g.label)).toEqual(['Library', 'Account', 'System']);
		expect(hrefs(none)).toEqual([
			'/library/item-types',
			'/library/connection-types',
			'/library/connections',
			'/library/saved-fields',
			'/library/examples',
			'/library/recently-deleted',
			'/settings/account',
			'/settings/preferences',
			'/settings/install',
			'/status',
			'/settings/about'
		]);
	});

	it('shows admin sections only to accounts holding their permission', () => {
		expect(adminHrefs(none)).toEqual([]);
		expect(adminHrefs(all)).toEqual([
			'/admin/users',
			'/admin/devices',
			'/admin/backups',
			'/admin/scheduled-tasks',
			'/settings/server'
		]);
	});

	it('checks each admin section against its own permission', () => {
		const onlyBackups: ManagePermissionCheck = (p) => p === 'backup:archive:read';
		expect(adminHrefs(onlyBackups)).toEqual(['/admin/backups']);
	});
});

describe('activeManageHref', () => {
	it('matches a section by its path', () => {
		expect(activeManageHref('/admin/users', all)).toBe('/admin/users');
	});

	it('ignores a trailing slash and deeper paths', () => {
		expect(activeManageHref('/admin/users/', all)).toBe('/admin/users');
		expect(activeManageHref('/library/item-types/abc', all)).toBe('/library/item-types');
	});

	it('is undefined on the hub pages and for sections the account cannot see', () => {
		expect(activeManageHref('/settings', all)).toBeUndefined();
		expect(activeManageHref('/admin', all)).toBeUndefined();
		expect(activeManageHref('/admin/users', none)).toBeUndefined();
	});
});

describe('main destinations', () => {
	it('lists Home, Items, Collections, Explore and Sources in that order', () => {
		expect(mainDestinations.map((item) => [item.label, item.href])).toEqual([
			['Home', '/'],
			['Items', '/items'],
			['Collections', '/collections'],
			['Explore', '/explore'],
			['Sources', '/sources']
		]);
	});

	it('shows Sources only while a source is turned on', () => {
		const labels = () => visibleDestinations().map((item) => item.label);

		enrichmentSources.set([]);
		expect(labels()).not.toContain('Sources');

		enrichmentSources.set([
			{
				key: 'tmdb',
				label: 'TMDB',
				needs_api_key: true,
				attribution: null,
				website: null,
				pictures_saveable: false,
				kinds: []
			}
		]);
		expect(labels()).toContain('Sources');
		enrichmentSources.set([]);
	});

	it('matches Home only on the home page, and the others by path prefix', () => {
		expect(activeManageHref('/', all)).toBe('/');
		expect(activeManageHref('/items/abc', all)).toBe('/items');
		expect(activeManageHref('/items/new', all)).toBe('/items');
		expect(activeManageHref('/collections/some-slug', all)).toBe('/collections');
		expect(activeManageHref('/explore', all)).toBe('/explore');
		expect(activeManageHref('/login', all)).toBeUndefined();
	});
});

describe('what changes the sources', () => {
	it.each([
		['enrichment_tmdb.enabled', true],
		['enrichment_open_library.rate_per_second', true],
		['backup.schedule', false],
		['enrichment', false]
	])('%s changes which sources are on: %s', (key, expected) => {
		expect(changesSources(key)).toBe(expected);
	});
});

describe('navigationPeers', () => {
	it('holds every destination the navigation lists, and the two hubs', () => {
		const peers = navigationPeers();
		for (const item of mainDestinations) expect(peers.has(item.href)).toBe(true);
		expect(peers.has('/items/new')).toBe(true);
		for (const group of manageGroups(() => true)) {
			for (const item of group.items) expect(peers.has(item.href)).toBe(true);
		}
		expect(peers.has('/settings')).toBe(true);
		expect(peers.has('/admin')).toBe(true);
	});

	it('does not hold a page inside a destination, such as one item or one collection', () => {
		const peers = navigationPeers();
		expect(peers.has('/items/123')).toBe(false);
		expect(peers.has('/collections/shelf')).toBe(false);
	});

	it('includes destinations the account may not see, since the address says where, not who', () => {
		const withoutAdmin = [...manageGroups(() => false).flatMap((g) => g.items)].map((i) => i.href);
		const peers = navigationPeers();
		expect([...peers]).toEqual(expect.arrayContaining(['/admin/users']));
		expect(withoutAdmin).not.toContain('/admin/users');
	});
});
