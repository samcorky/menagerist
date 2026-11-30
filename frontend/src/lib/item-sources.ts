import type {
	CandidateResponse,
	ItemSourceLinkResponse,
	ItemSourceResponse
} from '$lib/api/client';

// What the item page shows for the outside sources its type is enriched from: for each, whether
// the item is matched to a record there, and the words for the buttons.

export function linkedTo(source: ItemSourceResponse): boolean {
	return source.link !== null;
}

/** The status line and the name of the one action a source offers (also its accessible name). */
export function wordsFor(source: ItemSourceResponse): { status: string; action: string } {
	return linkedTo(source)
		? {
				status: `Matched to a record at ${source.provider_label}`,
				action: `Unlink from ${source.provider_label}`
			}
		: {
				status: 'Not matched to a record yet',
				action: `Link to a record at ${source.provider_label}`
			};
}

export function withLink(
	sources: ItemSourceResponse[],
	provider: string,
	link: ItemSourceLinkResponse
): ItemSourceResponse[] {
	return sources.map((s) => (s.provider === provider ? { ...s, link } : s));
}

export function withoutLink(sources: ItemSourceResponse[], provider: string): ItemSourceResponse[] {
	return sources.map((s) => (s.provider === provider ? { ...s, link: null } : s));
}

/** The text a search starts from: the item's name, so a first look needs no typing. */
export function searchStart(name: string): string {
	return name.trim();
}

/** One match as a single line: its title, and the detail that tells similar records apart. */
export function candidateLine(candidate: CandidateResponse): string {
	return candidate.subtitle ? `${candidate.title} (${candidate.subtitle})` : candidate.title;
}

/** The buttons a source shows for an item, in order: what it can do now. */
export function actionsFor(source: ItemSourceResponse): ('link' | 'enrich' | 'unlink')[] {
	return linkedTo(source) ? ['enrich', 'unlink'] : ['link', 'enrich'];
}

/** The name of the Enrich action for a source, which is also its accessible name. */
export function enrichLabel(source: ItemSourceResponse): string {
	return `Enrich from ${source.provider_label}`;
}
