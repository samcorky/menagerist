import { listEnrichmentRuns, type RunSummaryResponse } from '$lib/api/client';
import { memory } from '$lib/memory.svelte';

// When the person last opened the page listing what is waiting: kept in the memory store, so
// the badge clears on every device.
const SEEN_LIST = 'sources.waiting_seen';
const SEEN_KEY = 'seen';

/** The most runs read when counting; more than this many with work waiting is unlikely. */
const RUNS_READ = 100;

/** How many items a run leaves for the person: matches to confirm and details to fill in. */
export const waitingIn = (run: Pick<RunSummaryResponse, 'to_review' | 'to_fill' | 'undone_at'>) =>
	run.undone_at ? 0 : run.to_review + run.to_fill;

/** When a run left what it left: its end, or its start while it is still going. */
const leftAt = (run: Pick<RunSummaryResponse, 'finished_at' | 'started_at' | 'created_at'>) =>
	Date.parse(run.finished_at ?? run.started_at ?? run.created_at);

/** Whether a run's leavings came after `seen` (an ISO time, or empty for never). */
export function isNewSince(
	run: Pick<RunSummaryResponse, 'finished_at' | 'started_at' | 'created_at'>,
	seen: string
): boolean {
	const since = Date.parse(seen);
	return Number.isNaN(since) || leftAt(run) > since;
}

/**
 * What the person's runs leave them to do, read for the Sources badge in the sidebar and the
 * findings page. Dismissing a match, filling in details or undoing a run takes it out of the count
 * once `refresh` reads again. A failed read leaves the last count, so a passing fault never
 * hides or invents work.
 */
class SourcesWaiting {
	runs = $state<RunSummaryResponse[]>([]);
	#loading: Promise<void> | null = null;

	/** Items waiting across every run. */
	get count(): number {
		return this.runs.reduce((sum, run) => sum + waitingIn(run), 0);
	}

	/** Items waiting that came after the page listing them was last opened: the badge. */
	get fresh(): number {
		const seen = memory.entries(SEEN_LIST)[0]?.value.at ?? '';
		return this.runs.reduce((sum, run) => sum + (isNewSince(run, seen) ? waitingIn(run) : 0), 0);
	}

	/** Note that the person has now seen what is waiting, so the badge clears. */
	markSeen(): void {
		memory.remember(SEEN_LIST, SEEN_KEY, { at: new Date().toISOString() });
	}

	/** Read the runs, once; `refresh` reads them again. */
	load(refresh = false): Promise<void> {
		if (this.#loading && !refresh) return this.#loading;
		this.#loading = listEnrichmentRuns({ query: { limit: RUNS_READ } })
			.then((result) => {
				if (result.data) this.runs = result.data;
			})
			.catch(() => {});
		return this.#loading;
	}

	refresh(): Promise<void> {
		return this.load(true);
	}

	/** Replace the runs, for a caller that already read them (and for tests). */
	set(runs: RunSummaryResponse[]) {
		this.runs = runs;
	}
}

export const sourcesWaiting = new SourcesWaiting();
