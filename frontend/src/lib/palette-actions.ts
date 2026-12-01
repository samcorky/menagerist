import type { Permission } from '$lib/auth';
import { foldText } from '$lib/fold-text';
import { GROUP_CAPS, localScore, matchRank } from '$lib/palette-search';

// The commands the search popup can run, like the pages it can go to: a fixed list that lives in
// the browser, so no server call is made to find one. Choosing one runs it where choosing a result
// only navigates, so the list is short, each action that needs a form opens that form, and nothing
// destructive runs without asking first.

export type ActionId =
	| 'add-item'
	| 'add-collection'
	| 'theme-light'
	| 'theme-dark'
	| 'theme-system'
	| 'shortcuts'
	| 'sign-out';

export type PaletteAction = {
	id: ActionId;
	/** What the row says. */
	label: string;
	/** Other words a person might type for it ("logout", "dark mode"). */
	keywords: string[];
	/** Listed only to accounts that hold this permission. */
	permission?: Permission;
};

export const ACTIONS: PaletteAction[] = [
	{
		id: 'add-item',
		label: 'Add an item',
		keywords: ['new', 'create', 'capture'],
		permission: 'graph:item:write'
	},
	{
		id: 'add-collection',
		label: 'Add a collection',
		keywords: ['new', 'create'],
		permission: 'collections:collection:write'
	},
	{
		id: 'theme-light',
		label: 'Use the light theme',
		keywords: ['appearance', 'light mode', 'day']
	},
	{
		id: 'theme-dark',
		label: 'Use the dark theme',
		keywords: ['appearance', 'dark mode', 'night']
	},
	{
		id: 'theme-system',
		label: 'Use the device theme',
		keywords: ['appearance', 'system', 'auto', 'automatic']
	},
	{ id: 'shortcuts', label: 'Show keyboard shortcuts', keywords: ['help', 'keys', 'hotkeys'] },
	{ id: 'sign-out', label: 'Sign out', keywords: ['log out', 'logout', 'leave'] }
];

/** Whether an action runs only after the person agrees to it. */
export function needsConfirmation(id: ActionId): boolean {
	return id === 'sign-out';
}

/**
 * The actions the person may run whose name or keywords hold every word of the query, best
 * name match first. A word may be anywhere in an action's name or keywords, so "add item" finds
 * "Add an item".
 */
export function matchActions(
	query: string,
	can: (permission: Permission) => boolean
): PaletteAction[] {
	const words = foldText(query.trim()).split(/\s+/).filter(Boolean);
	if (words.length === 0) return [];
	const hits = ACTIONS.filter((action) => {
		if (action.permission && !can(action.permission)) return false;
		const text = foldText([action.label, ...action.keywords].join(' '));
		return words.every((word) => text.includes(word));
	});
	const q = words.join(' ');
	return hits
		.map((action, index) => ({ action, index, rank: matchRank(action.label, q) }))
		.sort((a, b) => a.rank - b.rank || a.index - b.index)
		.slice(0, GROUP_CAPS.actions)
		.map(({ action }) => action);
}

/**
 * How well an action matches, on the server's scale but halved, so a stray word never puts a
 * command above a result that matches as well as it does.
 */
export function actionScore(action: PaletteAction, query: string): number {
	return Math.round(localScore(action.label, query) / 2);
}
