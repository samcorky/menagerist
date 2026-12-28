import type { ChangeCountResponse, RunSummaryResponse } from '$lib/api/client';
import { itemsHref } from '$lib/dashboard';

/** How long away counts as having been away: a short absence has nothing to report. */
export const AWAY_MS = 6 * 60 * 60 * 1000;

/** How often the time last here is renewed while the app is in use. */
export const TOUCH_MS = 10 * 60 * 1000;

export type SummaryLine = { id: string; text: string; href: string };

/** The Items page, the most recently changed first: where a line about changed items opens. */
const CHANGED_HREF = itemsHref({ v: 1, where: null, sort: [{ by: 'updated', dir: 'desc' }] });

const items = (n: number) => `${n.toLocaleString()} ${n === 1 ? 'item' : 'items'}`;

const VERBS: Record<ChangeCountResponse['action'], string> = {
	created: 'added',
	updated: 'changed',
	deleted: 'deleted',
	restored: 'restored',
	added: 'added',
	removed: 'removed',
	purged: 'purged'
};

/** Who or what did it, as it reads after the verb. */
function byWhom(count: ChangeCountResponse): string {
	if (count.via_token) return 'with an access token';
	switch (count.cause) {
		case 'import':
			return 'by an import';
		case 'enrichment':
			return 'by enrichment';
		case 'bulk':
			return 'in bulk';
		case 'system':
			return 'by the system';
		default:
			return 'by you';
	}
}

/** One count as a sentence: "12 items enriched", "3 items added by an import". */
export function changeText(count: ChangeCountResponse): string {
	if (!count.via_token && count.action === 'created' && count.cause === 'import') {
		return `${items(count.items)} imported`;
	}
	if (!count.via_token && count.action === 'updated' && count.cause === 'enrichment') {
		return `${items(count.items)} enriched`;
	}
	return `${items(count.items)} ${VERBS[count.action]} ${byWhom(count)}`;
}

/**
 * What to tell a person who has been away: the changes they did not make, what is waiting
 * for them, what a scan found in their collection, and a new version of the app. Nothing at all when none of those apply.
 */
export function summaryLines(
	counts: readonly ChangeCountResponse[],
	waiting: number,
	gaps: number,
	update: { from: string; to: string } | null,
	overnight: readonly Pick<RunSummaryResponse, 'id' | 'filled' | 'fields_written'>[] = []
): SummaryLine[] {
	const lines: SummaryLine[] = counts
		.filter((count) => count.items > 0)
		.map((count) => ({
			id: `${count.action}:${count.cause}:${count.via_token}`,
			text: changeText(count),
			href: CHANGED_HREF
		}));
	// What the scheduled check filled in by itself (#1791), each run with its own Undo.
	for (const run of overnight) {
		const details = run.fields_written ?? 0;
		lines.push({
			id: `filled:${run.id}`,
			text: `Filled in ${details.toLocaleString()} ${details === 1 ? 'detail' : 'details'} on ${items(run.filled)} overnight`,
			href: `/sources/runs/${run.id}`
		});
	}
	if (waiting > 0) {
		lines.push({
			id: 'waiting',
			text: `${items(waiting)} waiting for you to look at`,
			href: '/sources'
		});
	}
	if (gaps > 0) {
		lines.push({
			id: 'gaps',
			text: `${gaps} new ${gaps === 1 ? 'finding' : 'findings'} in your collection`,
			href: '/sources/findings'
		});
	}
	if (update) {
		lines.push({ id: 'update', text: `Updated to version ${update.to}`, href: '/status' });
	}
	return lines;
}
