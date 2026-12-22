import type { CollectionFindingResponse } from '$lib/api/client';

// The words for what a scan found: the person has some of a collection, director or author's
// works but not all of them.

type Gap = Pick<CollectionFindingResponse, 'have' | 'total' | 'at_least'>;

/** "2 of 6", or "2 of 20 or more" where the source lists no more than it would show. */
export function haveOf(gap: Gap): string {
	return `${gap.have} of ${gap.total}${gap.at_least ? ' or more' : ''}`;
}

/** What a connection finding says: how many of the people you have are not connected. */
export function connectionLine(
	finding: Pick<CollectionFindingResponse, 'have' | 'total' | 'group_label'>
): string {
	const people = finding.have === 1 ? 'person' : 'people';
	const lead =
		finding.have === finding.total
			? `${finding.have} ${people} you have`
			: `${finding.have} of the ${finding.total} people you have`;
	return `${lead} in ${finding.group_label.toLowerCase()} not connected`;
}

/** The titles still missing, as many as fit on a line, then how many more there are. */
export function missingLine(gap: Gap & { missing: { title: string }[] }, shown = 3): string {
	const titles = gap.missing.slice(0, shown).map((record) => record.title);
	const more = gap.total - gap.have - titles.length;
	return more > 0 ? `${titles.join(', ')} and ${more} more` : titles.join(', ');
}
