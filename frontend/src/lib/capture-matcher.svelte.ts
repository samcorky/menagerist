import {
	enrichItem,
	linkItemToRecord,
	listTypeSources,
	lookUpRecords,
	type NodeTypeResponse
} from '$lib/api/client';
import { confidentMatch, kindsToAsk, matchesOf, type CaptureMatch } from '$lib/capture-matches';

/**
 * The records a scanned code finds at the sources of the chosen item type, shown in Quick
 * capture before the item is saved. It never blocks adding the item: no source, no match or a
 * source that is down all leave `matches` empty, and the form as it was.
 */
export class CaptureMatcher {
	matches = $state<CaptureMatch[]>([]);
	/** The match the item will be saved against, or null. */
	chosen = $state<CaptureMatch | null>(null);
	/** Whether the choice was made for the person (one match) rather than by them. */
	automatic = $state(false);
	loading = $state(false);
	private seq = 0;

	/** Look for `code` at the type's sources. A new search forgets the last. */
	async search(type: NodeTypeResponse | undefined, code: string | null): Promise<void> {
		const mine = ++this.seq;
		this.matches = [];
		this.chosen = null;
		this.automatic = false;
		if (!type || !code) {
			this.loading = false;
			return;
		}
		this.loading = true;
		try {
			const sources = await listTypeSources({ path: { node_type_id: type.id } });
			const kinds = kindsToAsk(sources.data ?? []);
			if (mine !== this.seq) return;
			if (kinds.length === 0) return;
			const result = await lookUpRecords({ body: { text: code, kinds } });
			if (mine !== this.seq) return;
			this.matches = matchesOf(result.data ?? []);
			const only = confidentMatch(this.matches);
			this.chosen = only;
			this.automatic = only !== null;
		} catch {
			// A source that cannot be asked is the same as one with nothing: the form carries on.
		} finally {
			if (mine === this.seq) this.loading = false;
		}
	}

	choose(match: CaptureMatch | null): void {
		this.chosen = match;
		this.automatic = false;
	}

	forget(): void {
		this.seq++;
		this.matches = [];
		this.chosen = null;
		this.automatic = false;
		this.loading = false;
	}

	/**
	 * Match the saved item to the chosen record and fill its empty fields from it. Both are
	 * best effort: the item is already saved, so a failure is returned for the caller to say.
	 */
	async attach(itemId: string): Promise<boolean> {
		const match = this.chosen;
		if (!match) return true;
		const linked = await linkItemToRecord({
			path: { node_id: itemId, provider: match.provider },
			body: { external_id: match.record.external_id }
		});
		if (linked.error) return false;
		const filled = await enrichItem({ path: { node_id: itemId } });
		return !filled.error;
	}
}
