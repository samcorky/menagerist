import { navigating, page } from '$app/state';

/**
 * Whether a navigation to another page is under way. A page that writes its own address late (a
 * debounced search box) must not then, or the write cancels the navigation the person asked for.
 */
export function leavingPage(): boolean {
	const to = navigating.to?.url.pathname;
	return to !== undefined && to !== page.url.pathname;
}
