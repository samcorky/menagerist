import type { OnNavigate } from '@sveltejs/kit';

type NavigationEnd = { route: { id: string | null }; url: { pathname: string } } | null;

/**
 * Whether a navigation gets the page-change view transition.
 *
 * A `goto` that stays on the same route is a page rewriting its own address (a collection's
 * id replaced by its slug, filters written to the query string). Animating it would fade the
 * whole page and, while the transition runs, swallow clicks. Back and Forward between two
 * states of the same page (a narrowed list and the plain one) are the same.
 *
 * `browserAnimated` is what the browser said of a Back or Forward it showed itself, as a swipe
 * does: a second movement on top of it is not wanted.
 */
export function animatesNavigation(navigation: {
	type: OnNavigate['type'];
	from: NavigationEnd;
	to: NavigationEnd;
	browserAnimated?: boolean;
}): boolean {
	const from = navigation.from?.route.id;
	const to = navigation.to?.route.id;
	if (navigation.type === 'goto') return !(from && to && from === to);
	if (navigation.type === 'popstate')
		return (
			!navigation.browserAnimated && navigation.from?.url.pathname !== navigation.to?.url.pathname
		);
	return true;
}

/** The destinations the nav bar and sidebar switch between: peers, not steps in a journey. */
const TOP_LEVEL_PATHS = new Set(['/', '/items', '/collections', '/settings']);

/**
 * How the page change should move. Back through history slides the way the user went, as does
 * an in-page Back that has no history to go through (`goesUp`). Opening a
 * destination (a place the navigation lists: `peers`) only fades, wherever it is opened from, as
 * left and right would imply an order the destinations do not have. Every other navigation,
 * Forward included, is a step on: into an item, a collection or a settings group.
 */
export function navigationDirection(
	navigation: {
		type: OnNavigate['type'];
		delta?: number;
		/** Not read: where the person came from makes no difference. */
		from?: unknown;
		to?: { url: { pathname: string } } | null;
	},
	peers: ReadonlySet<string> = TOP_LEVEL_PATHS,
	goesUp = false
): 'forward' | 'back' | 'fade' {
	if (goesUp) return 'back';
	if (navigation.type === 'popstate') return (navigation.delta ?? 0) < 0 ? 'back' : 'forward';
	return peers.has(navigation.to?.url.pathname ?? '') ? 'fade' : 'forward';
}

let upNext = false;

/** The next page change goes up to a parent page: it moves as Back does, though it is new. */
export function goesUpNext(): void {
	upNext = true;
}

/** Whether this page change goes up, asked once so that the one after it does not. */
export function takeGoesUp(): boolean {
	const up = upNext;
	upNext = false;
	return up;
}
