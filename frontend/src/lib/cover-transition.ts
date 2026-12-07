// The picture on a card and the cover on the item page it opens are one thing, so the page change
// morphs the first into the second (a shared-element view transition) instead of sliding two
// different pictures past each other. The browser pairs them by this name, which only one element
// may hold at a time: the card the person clicked takes it just before the page changes, and the
// loading page's cover holds it when it arrives.

export const HERO_NAME = 'item-cover';

/** Let go of the name wherever a card holds it. */
export function clearHero(): void {
	if (typeof document === 'undefined') return;
	for (const el of document.querySelectorAll<HTMLElement>('[data-cover-hero]')) {
		el.style.viewTransitionName = '';
	}
}

/** Give the clicked card's picture the name, if it is showing one, so the page can take it on. */
export function takeHero(card: Element | null): void {
	clearHero();
	const hero = card?.querySelector<HTMLElement>('[data-cover-hero]');
	if (hero?.querySelector('img')) hero.style.viewTransitionName = HERO_NAME;
}
