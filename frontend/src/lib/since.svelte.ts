import {
	getVersion,
	listCollectionFindings,
	listEnrichmentRuns,
	summariseItemChanges,
	type ChangeCountResponse,
	type RunSummaryResponse
} from '$lib/api/client';
import { memory } from '$lib/memory.svelte';
import { preferences } from '$lib/preferences.svelte';
import { sourcesWaiting } from '$lib/sources-waiting.svelte';
import { AWAY_MS, TOUCH_MS, summaryLines, type SummaryLine } from '$lib/since-summary';

// Three one-entry lists in the memory store; each entry's time is the server's.
const LAST_HERE = 'home.last_here';
const DISMISSED = 'home.summary_dismissed';
const VERSION_SEEN = 'home.version_seen';

/** When a list's one entry was last written, or null when it never was. */
function timeOf(list: string): number | null {
	const entry = memory.entries(list)[0];
	return entry ? Date.parse(entry.at) : null;
}

async function currentVersion(): Promise<string | null> {
	try {
		return (await getVersion()).data?.current_version ?? null;
	} catch {
		return null;
	}
}

async function changesSince(since: number): Promise<ChangeCountResponse[]> {
	try {
		const result = await summariseItemChanges({
			query: { since: new Date(since).toISOString() }
		});
		return result.data ?? [];
	} catch {
		return [];
	}
}

/** How many findings a scan made after `since`: gaps and connections not yet seen. */
async function findingsSince(since: number): Promise<number> {
	try {
		const result = await listCollectionFindings();
		return (result.data ?? []).filter((f) => Date.parse(f.created_at) > since).length;
	} catch {
		return 0;
	}
}

/** The scheduled check's enrich runs that wrote something after `since` and stand. */
async function filledSince(since: number): Promise<RunSummaryResponse[]> {
	try {
		const result = await listEnrichmentRuns({ query: { limit: 20 } });
		return (result.data ?? []).filter(
			(run) =>
				run.kind === 'enrich' &&
				run.scheduled &&
				run.filled > 0 &&
				!run.undone_at &&
				run.finished_at !== null &&
				run.finished_at !== undefined &&
				Date.parse(run.finished_at) > since
		);
	} catch {
		return [];
	}
}

/**
 * "Since you were last here": what changed while the person was away. The time they were last
 * here is kept in the memory store, so it holds across devices, and stands still while a summary
 * waits to be dismissed, so a reload does not lose it.
 */
class SinceSummary {
	lines = $state<SummaryLine[]>([]);
	#version: string | null = null;
	#started = false;
	#timer: ReturnType<typeof setInterval> | undefined;

	/** Work out the summary once the person's memory and preferences are in, then keep the time. */
	async begin(ready: Promise<unknown>): Promise<void> {
		if (this.#started) return;
		this.#started = true;
		await ready;
		const on = preferences.value('home.since_summary') !== false;
		const anchor = Math.max(timeOf(LAST_HERE) ?? 0, timeOf(DISMISSED) ?? 0) || null;
		this.#version = await currentVersion();
		const seen = memory.entries(VERSION_SEEN)[0]?.value.version ?? null;
		const update =
			on && this.#version && seen && seen !== this.#version
				? { from: seen, to: this.#version }
				: null;
		const away = anchor !== null && Date.now() - anchor >= AWAY_MS;
		let counts: ChangeCountResponse[] = [];
		let waiting = 0;
		let gaps = 0;
		let filled: RunSummaryResponse[] = [];
		if (on && away && anchor !== null) {
			[counts, gaps, filled] = await Promise.all([
				changesSince(anchor),
				findingsSince(anchor),
				filledSince(anchor),
				sourcesWaiting.load()
			]);
			waiting = sourcesWaiting.count;
		}
		if (!this.#started) return;
		this.lines = on ? summaryLines(counts, waiting, gaps, update, filled) : [];
		if (this.lines.length === 0) this.#settle();
		document.addEventListener('visibilitychange', this.#onVisibility);
		this.#timer = setInterval(() => this.#touch(), TOUCH_MS);
	}

	/** The person has read it: the next summary covers what happens from now. */
	dismiss(): void {
		this.lines = [];
		memory.remember(DISMISSED, 'dismissed');
		this.#settle();
	}

	/** Forget the account's summary; called as the session ends. */
	reset(): void {
		this.#started = false;
		this.lines = [];
		this.#version = null;
		clearInterval(this.#timer);
		if (typeof document !== 'undefined') {
			document.removeEventListener('visibilitychange', this.#onVisibility);
		}
	}

	/** Nothing to tell, or it has been told: note the version and that the person is here. */
	#settle(): void {
		if (this.#version) memory.remember(VERSION_SEEN, 'seen', { version: this.#version });
		memory.remember(LAST_HERE, 'active');
	}

	/** Renew the time last here, at most every `TOUCH_MS`, and never while a summary waits. */
	#touch(): void {
		if (this.lines.length > 0) return;
		const at = timeOf(LAST_HERE);
		if (at === null || Date.now() - at >= TOUCH_MS) memory.remember(LAST_HERE, 'active');
	}

	#onVisibility = (): void => {
		if (document.visibilityState === 'hidden') this.#touch();
	};
}

export const sinceSummary = new SinceSummary();
