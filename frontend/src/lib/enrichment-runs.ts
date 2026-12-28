import type { RunFillResponse, RunResponse, RunSummaryResponse as Run } from '$lib/api/client';
import { itemCount } from '$lib/bulk-actions';
import { formatDateTime, formatDay, formatTime } from '$lib/format-date';
import { valueText } from '$lib/review';

// The words for a run in the enrichment queue: what it is, where it has got to and what came of it.

export function runTitle(run: Run): string {
	const doing =
		({ fill: 'Filling', scan: 'Scanning', enrich: 'Enriching' } as Record<string, string>)[
			run.kind
		] ?? 'Linking';
	const title = `${doing} ${itemCount(run.total)}`;
	// A run the scheduled check queued, told apart from the person's own.
	return run.scheduled ? `Scheduled check · ${title}` : title;
}

export function statusWords(run: Run): string {
	if (run.undone_at) return 'Undone';
	const reached = `${run.done} of ${run.total}`;
	switch (run.status) {
		case 'queued':
			return 'Waiting its turn';
		case 'running':
			return `Working: ${reached}`;
		case 'paused':
			return `Paused at ${reached}`;
		case 'cancelled':
			return `Cancelled after ${reached}`;
		case 'failed':
			return 'Could not finish';
		default:
			return 'Finished';
	}
}

export function runCounts(run: Run): string {
	// An enrich run fills linked items at once, and leaves the rest alone: "12 enriched · 3 not linked yet".
	if (run.kind === 'enrich') {
		const parts = [
			run.filled > 0 && `${run.filled} enriched`,
			run.to_review > 0 && `${run.to_review} ${run.to_review === 1 ? 'needs' : 'need'} you`,
			run.found_nothing > 0 && `${run.found_nothing} nothing to fill`,
			run.unlinked > 0 && `${run.unlinked} not linked yet`,
			run.failed > 0 && `${run.failed} could not be read`
		].filter(Boolean);
		return parts.join(' · ') || 'Nothing yet';
	}
	const parts = [
		run.linked > 0 && `${run.linked} ${run.linked === 1 ? 'link' : 'links'} made`,
		run.to_fill > 0 && `${run.to_fill} ${run.to_fill === 1 ? 'has' : 'have'} details to fill in`,
		run.filled > 0 && `${run.filled} filled in`,
		run.to_review > 0 && `${run.to_review} ${run.to_review === 1 ? 'needs' : 'need'} you`,
		run.found > 0 && `${run.found} ${run.found === 1 ? 'gap' : 'gaps'} found`,
		run.found_nothing > 0 && `${run.found_nothing} nothing found`,
		run.failed > 0 && `${run.failed} could not be read`
	].filter(Boolean);
	return parts.join(' · ') || 'Nothing yet';
}

export function runPercent(run: Run): number {
	return run.total > 0 ? Math.round((run.done / run.total) * 100) : 0;
}

/** The items a fill run found details for and has not yet written. */
export function waitingToFill(run: Pick<RunResponse, 'results'>) {
	return run.results.filter((result) => result.fill.length > 0);
}

// How many fields a row names before "and N more", and how long a value may run.
const FILL_SHOWN = 3;
const FILL_VALUE = 40;

/** "Birthplace: Leeds · Height: 1.93 · and 2 more": what a fill would write, by field title. */
export function fillLine(fill: RunFillResponse[]): string {
	const parts = fill.slice(0, FILL_SHOWN).map(({ title, value }) => {
		const text = valueText(value).replace(/\s+/g, ' ').trim();
		if (!text) return title;
		const short = text.length > FILL_VALUE ? `${text.slice(0, FILL_VALUE - 1).trimEnd()}…` : text;
		return `${title}: ${short}`;
	});
	if (fill.length > FILL_SHOWN) parts.push(`and ${fill.length - FILL_SHOWN} more`);
	return parts.join(' · ');
}

/** Whether more is coming without the person doing anything, so the page should look again. */
export function isMoving(run: Run): boolean {
	return run.status === 'queued' || run.status === 'running';
}

export const isOver = (run: Run) => ['finished', 'cancelled', 'failed'].includes(run.status);

/** Why a source could not do something, naming the source unless its sentence already does. */
export function failureLine(label: string, reason: string): string {
	return !label || reason.includes(label) ? reason : `${label}: ${reason}`;
}

/** One link a run made, with the item it was made for. */
export type MadeLink = {
	/** Unique across the run: an item can be linked to several sources. */
	key: string;
	itemId: string;
	provider: string;
	externalId: string;
	title: string;
	/** When it was made; null for a run from before links were timed. */
	madeAt: string | null;
	/** Why, when sources agreeing on the item made it; empty otherwise. */
	because: string;
};

/** Every link the run made, in the order the items were worked. */
export function madeLinks(run: Pick<RunResponse, 'results'>): MadeLink[] {
	return run.results.flatMap((result) =>
		result.linked.map((made) => ({
			key: `${result.item_id}:${made.provider}`,
			itemId: result.item_id,
			provider: made.provider,
			externalId: made.external_id,
			title: made.title,
			madeAt: made.made_at ?? null,
			because: made.because ?? ''
		}))
	);
}

/**
 * When a run was worked, as a range in the person's own zone and clock: the day once when it
 * stayed within one, both ends in full when it did not, and just the start while it is still
 * going. Null for a run no worker has taken up yet.
 */
export function timeRange(run: Pick<Run, 'started_at' | 'finished_at'>): string | null {
	const start = run.started_at;
	if (!start) return null;
	const from = formatDateTime(start).local;
	const end = run.finished_at;
	if (!end) return `From ${from}`;
	return formatDay(start) === formatDay(end)
		? `${from} – ${formatTime(end)}`
		: `${from} – ${formatDateTime(end).local}`;
}
