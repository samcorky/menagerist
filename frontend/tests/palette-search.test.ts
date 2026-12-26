import { describe, it, expect } from 'vitest';
import {
	GROUP_CAPS,
	PAGES,
	matchRank,
	rankByName,
	matchPages,
	paletteLayout,
	roleLabel,
	savedFieldKind,
	EXAMPLE_PACKS_PAGE,
	SAVED_FIELDS_PAGE,
	USERS_PAGE,
	preferencePath,
	settingPath,
	taskPath,
	descriptionSnippet,
	localScore,
	orderGroups
} from '../src/lib/palette-search';
import { foldText } from '../src/lib/fold-text';

describe('GROUP_CAPS', () => {
	it('caps each group', () => {
		expect(GROUP_CAPS).toEqual({
			items: 5,
			collections: 3,
			views: 3,
			itemTypes: 3,
			savedFields: 3,
			packs: 3,
			users: 3,
			pages: 4,
			actions: 4,
			preferences: 4,
			settings: 4,
			tasks: 3,
			collectionItems: 5
		});
	});
});

describe('matchRank', () => {
	it('orders exact, prefix, word prefix, other', () => {
		expect(matchRank('Film', 'film')).toBe(0);
		expect(matchRank('Filmography', 'film')).toBe(1);
		expect(matchRank('Short film', 'film')).toBe(2);
		expect(matchRank('Telefilm', 'film')).toBe(3);
	});
	it('ignores case and surrounding whitespace in the query', () => {
		expect(matchRank('FILM', '  fILm ')).toBe(0);
	});
	it('treats non-letters and digits as word breaks', () => {
		expect(matchRank('Sci-fi film', 'fi')).toBe(2);
		expect(matchRank('a_b2c', 'b2')).toBe(2);
	});
});

describe('rankByName', () => {
	it('sorts by rank and keeps input order for ties', () => {
		const rows = [
			{ n: 'Telefilm' },
			{ n: 'Film b' },
			{ n: 'Short film' },
			{ n: 'Film a' },
			{ n: 'film' }
		];
		expect(rankByName(rows, 'film', (r) => r.n).map((r) => r.n)).toEqual([
			'film',
			'Film b',
			'Film a',
			'Short film',
			'Telefilm'
		]);
	});
	it('does not mutate the input', () => {
		const rows = ['b film', 'film'];
		rankByName(rows, 'film', (r) => r);
		expect(rows).toEqual(['b film', 'film']);
	});
});

describe('PAGES', () => {
	it('lists the app pages', () => {
		expect(PAGES.map((p) => p.path)).toEqual([
			'/',
			'/items',
			'/collections',
			'/explore',
			'/settings',
			'/library/item-types',
			'/library/connections',
			'/library/connection-types',
			'/library/saved-fields',
			'/library/examples',
			'/status',
			'/settings/about'
		]);
	});
});

describe('matchPages', () => {
	it('matches on label', () => {
		expect(matchPages('explo')).toEqual([{ label: 'Explore', path: '/explore' }]);
	});
	it('matches on keyword', () => {
		expect(matchPages('connections').map((p) => p.label)).toEqual([
			'Connections',
			'Connection types'
		]);
	});
	it('yields nothing for an empty query', () => {
		expect(matchPages('')).toEqual([]);
		expect(matchPages('   ')).toEqual([]);
	});
	it('ranks and caps results', () => {
		const result = matchPages('s');
		expect(result.length).toBeLessThanOrEqual(GROUP_CAPS.pages);
		expect(result.length).toBe(GROUP_CAPS.pages);
		expect(result[0].label).toBe('Settings');
	});
	it('treats regex characters literally', () => {
		expect(matchPages('(')).toEqual([]);
		expect(matchPages('*')).toEqual([]);
	});
});

describe('accent-insensitive matching', () => {
	it('folds case and accents', () => {
		expect(foldText('Café ÉCOLE')).toBe('cafe ecole');
		expect(foldText('cafe\u0301')).toBe('cafe');
	});
	it('ranks across accents at every level', () => {
		expect(matchRank('Café', 'cafe')).toBe(0);
		expect(matchRank('Cafe', 'café')).toBe(0);
		expect(matchRank('Café noir', 'cafe')).toBe(1);
		expect(matchRank('Le café', 'CAFE')).toBe(2);
		expect(matchRank('Le café-bar', 'cafe')).toBe(2);
		expect(matchRank('Bureau', 'cafe')).toBe(3);
	});
	it('matches pages by folded query', () => {
		expect(matchPages('ÎTEMS').map((p) => p.path)).toContain('/items');
	});
});

describe('result links', () => {
	it('points a setting at its section and anchor, and a task at its row', () => {
		expect(settingPath({ key: 'backup.keep_last', group: 'backup' })).toBe(
			'/settings/server?section=backup#setting-backup.keep_last'
		);
		expect(preferencePath({ key: 'datetime.clock', group: 'datetime' })).toBe(
			'/settings/preferences?section=datetime#setting-datetime.clock'
		);
		expect(taskPath({ job_key: 'nightly backup' })).toBe(
			'/admin/scheduled-tasks#job-nightly backup'
		);
	});
});

describe('paletteLayout', () => {
	const first = (path: string) => paletteLayout(path).order[0];
	it('keeps the usual order away from any context', () => {
		expect(paletteLayout('/').order).toEqual([
			'items',
			'collections',
			'views',
			'itemTypes',
			'savedFields',
			'packs',
			'pages',
			'actions',
			'preferences',
			'settings',
			'tasks',
			'users'
		]);
		expect(paletteLayout('/').collection).toBeNull();
	});
	it('puts what the person is looking at first and keeps every group', () => {
		expect(first('/collections')).toBe('collections');
		expect(first('/library/item-types')).toBe('itemTypes');
		expect(paletteLayout('/admin/scheduled-tasks').order.slice(0, 2)).toEqual([
			'tasks',
			'settings'
		]);
		expect(paletteLayout('/settings/server').order.slice(0, 2)).toEqual(['settings', 'tasks']);
		expect(first('/admin')).toBe('settings');
		expect(first('/items/')).toBe('items');
		expect(paletteLayout('/settings/server').order).toHaveLength(12);
		expect(paletteLayout('/settings/preferences').order[0]).toBe('preferences');
	});
	it('leads with saved fields, example packs or users on the page that holds them', () => {
		expect(first('/library/saved-fields')).toBe('savedFields');
		expect(first('/library/examples')).toBe('packs');
		expect(first('/explore')).toBe('views');
		expect(first('/explore/views/near-london')).toBe('views');
		// The users page leads with people, not the settings every other admin page leads with.
		expect(paletteLayout('/admin/users').order.slice(0, 1)).toEqual(['users']);
		expect(paletteLayout('/admin/devices').order[0]).toBe('settings');
	});
	it('leads with the collection items on a collection page', () => {
		const layout = paletteLayout('/collections/my%20films');
		expect(layout.collection).toBe('my films');
		expect(layout.order[0]).toBe('collectionItems');
		expect(layout.order).toHaveLength(13);
		expect(paletteLayout('/collections/%E0%A4%A').collection).toBe('%E0%A4%A');
	});
	it('gives no group extra rows when no page leads', () => {
		expect(paletteLayout('/').caps).toEqual(GROUP_CAPS);
	});
	it('gives only the leading group extra rows', () => {
		const { caps } = paletteLayout('/settings/server');
		expect(caps.settings).toBe(GROUP_CAPS.settings + 3);
		expect(caps.tasks).toBe(GROUP_CAPS.tasks);
	});
});

describe('saved field and person wording', () => {
	it('names the three saved field kinds as the Saved fields page does', () => {
		expect(savedFieldKind('field')).toBe('Field');
		expect(savedFieldKind('field_set')).toBe('Field group');
		expect(savedFieldKind('choice_list')).toBe('List');
		expect(savedFieldKind(null)).toBe('Field');
	});
	it('words a role as the Users page does', () => {
		expect(roleLabel('admin')).toBe('Administrator');
		expect(roleLabel('member')).toBe('Member');
		expect(roleLabel(undefined)).toBe('Member');
	});
	it('opens the page that holds each kind', () => {
		expect(SAVED_FIELDS_PAGE).toBe('/library/saved-fields');
		expect(EXAMPLE_PACKS_PAGE).toBe('/library/examples');
		expect(USERS_PAGE).toBe('/admin/users');
	});
});

describe('descriptionSnippet', () => {
	const long =
		'This is a rather long description about how many backups are kept before the oldest goes away for good and cannot be brought back again later on';
	it('quotes the description around the hit, accent-insensitively', () => {
		expect(descriptionSnippet('Retention', 'Keeps the backups', 'BACKUPS')).toBe(
			'Keeps the backups'
		);
		expect(descriptionSnippet('Retention', 'Café menu', 'cafe')).toBe('Café menu');
		const snippet = descriptionSnippet('Retention', long, 'oldest');
		expect(snippet?.startsWith('…')).toBe(true);
		expect(snippet?.endsWith('…')).toBe(true);
		expect(snippet).toContain('oldest');
	});
	it('says nothing when the title matched or the description did not', () => {
		expect(descriptionSnippet('Backups to keep', long, 'backups')).toBeNull();
		expect(descriptionSnippet('Retention', long, 'zebra')).toBeNull();
		expect(descriptionSnippet('Retention', null, 'x')).toBeNull();
		expect(descriptionSnippet('Retention', long, '  ')).toBeNull();
	});
});

describe('localScore', () => {
	it('uses the same scale as the server for rows the browser ranks', () => {
		expect(localScore('Film', 'film')).toBe(100);
		expect(localScore('Filmography', 'film')).toBe(80);
		expect(localScore('Short film', 'film')).toBe(60);
		expect(localScore('Telefilm', 'film')).toBe(40);
	});
});

describe('orderGroups', () => {
	const pageOrder = [
		'collectionItems',
		'items',
		'collections',
		'itemTypes',
		'pages',
		'settings',
		'tasks'
	] as const;
	it('puts the group with the best match first', () => {
		const order = orderGroups([...pageOrder], { items: 40, settings: 100 });
		expect(order.slice(0, 2)).toEqual(['settings', 'items']);
	});
	it('lets the page break a tie, and keeps empty groups last in page order', () => {
		const order = orderGroups([...pageOrder], { tasks: 80, items: 80, collections: 80 });
		expect(order).toEqual([
			'items',
			'collections',
			'tasks',
			'collectionItems',
			'itemTypes',
			'pages',
			'settings'
		]);
	});
});
