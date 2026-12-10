import {
	enrichItem,
	linkItemToRecord,
	listTypeSources,
	lookUpRecords,
	type NodeTypeResponse
} from '$lib/api/client';
import { confidentMatch, kindsToAsk, matchesOf, type CaptureMatch } from '$lib/capture-matches';

/**
 * The records a scanned code or a typed name finds at the sources, offered before an item is
 * saved: the chosen type's sources, or with no type those of every type. It never blocks adding
 * the item: no source, no match or a source that is down all leave `matches` empty, and the
 * form as it was.
 */
export class CaptureMatcher {
	matches = $state<CaptureMatch[]>([]);
	/** The match the item will be saved against, or null. */
	chosen = $state<CaptureMatch | null>(null);
	/** Whether the choice was made for the person (one match) rather than by them. */
	automatic = $state(false);
	loading = $state(false);
	/** Whether what was last asked was a scanned code rather than a typed name. */
	byCode = $state(false);
	private seq = 0;
	private asked: string | null = null;

	/** Look for `text` at the sources. A new search forgets the last. */
	async search(
		type: NodeTypeResponse | undefined,
		text: string | null,
		byCode: boolean
	): Promise<void> {
		// A record the person picked stays while the type still takes it: the name typed to
		// find it may be tidied afterwards. Another code is another thing.
		const picked = this.automatic ? null : this.chosen;
		if (picked && type && picked.typeIds.includes(type.id) && (!byCode || text === this.asked)) {
			return;
		}
		const mine = ++this.seq;
		this.matches = [];
		this.chosen = null;
		this.automatic = false;
		this.asked = text;
		this.byCode = byCode;
		if (!text) {
			this.loading = false;
			return;
		}
		this.loading = true;
		try {
			let kinds: { provider: string; kind: string }[] | undefined;
			if (type) {
				const sources = await listTypeSources({ path: { node_type_id: type.id } });
				kinds = kindsToAsk(sources.data ?? []);
				if (mine !== this.seq || kinds.length === 0) return;
			}
			// With no kinds named, the server asks those the person's types use.
			const result = await lookUpRecords({ body: { text, kinds } });
			if (mine !== this.seq) return;
			this.matches = matchesOf(result.data ?? [], type?.id);
			// Only a code in a chosen type is sure enough to fill in without asking.
			const only = type && byCode ? confidentMatch(this.matches) : null;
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
