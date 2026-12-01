import {
	createNode,
	linkItemToRecord,
	type CandidateResponse,
	type ItemSourceLinkResponse,
	type NodeResponse
} from '$lib/api/client';
import { errorMessage, networkAwareError } from '$lib/api/errors';

// Making items from records a source offered: for each record, an item named after it in the chosen
// type, matched to the record. Done for a list, so a search can add several at once, and each
// record's outcome is its own: one that fails leaves the others made.

/** What one record came to. */
export type CreateOutcome =
	| { status: 'created'; candidate: CandidateResponse; item: NodeResponse }
	/** The item was made but could not be matched to its record; it is there, unlinked. */
	| { status: 'unlinked'; candidate: CandidateResponse; item: NodeResponse; message: string }
	| { status: 'failed'; candidate: CandidateResponse; message: string };

/** The two calls, so a test can answer them without a server. */
export type CreateCalls = {
	create: (body: { name: string; type: string }) => Promise<CallResult<NodeResponse>>;
	link: (
		itemId: string,
		provider: string,
		externalId: string
	) => Promise<CallResult<ItemSourceLinkResponse>>;
};

type CallResult<T> = { data?: T; error?: unknown; response?: Response | null };

const calls: CreateCalls = {
	create: (body) => createNode({ body }),
	link: (itemId, provider, externalId) =>
		linkItemToRecord({
			path: { node_id: itemId, provider },
			body: { external_id: externalId }
		})
};

/** Why a call failed, in words for the person: the server's, or that they are offline. */
function why(result: CallResult<unknown>): string {
	if (!result.response) return networkAwareError(result).title;
	return errorMessage(result.error);
}

/**
 * Make an item of type `typeSlug` for each record, one after another, and match it to the record.
 * The records are not made in parallel: each match asks the source for the record, which the server
 * holds to the source's rate.
 */
export async function createItemsFromRecords(
	records: readonly CandidateResponse[],
	provider: string,
	typeSlug: string,
	api: CreateCalls = calls
): Promise<CreateOutcome[]> {
	const outcomes: CreateOutcome[] = [];
	for (const candidate of records) {
		const made = await api.create({ name: candidate.title, type: typeSlug });
		if (made.error || !made.data) {
			outcomes.push({ status: 'failed', candidate, message: why(made) });
			continue;
		}
		const linked = await api.link(made.data.id, provider, candidate.external_id);
		outcomes.push(
			linked.error || !linked.data
				? { status: 'unlinked', candidate, item: made.data, message: why(linked) }
				: { status: 'created', candidate, item: made.data }
		);
	}
	return outcomes;
}

/** The items that now exist, linked or not, in the order the records were given. */
export function madeItems(outcomes: readonly CreateOutcome[]): NodeResponse[] {
	return outcomes.flatMap((o) => (o.status === 'failed' ? [] : [o.item]));
}

/** A sentence for the toast: what was made and what was not. */
export function outcomeSummary(outcomes: readonly CreateOutcome[]): {
	title: string;
	description?: string;
	ok: boolean;
} {
	const made = outcomes.filter((o) => o.status === 'created').length;
	const unlinked = outcomes.filter((o) => o.status === 'unlinked');
	const failed = outcomes.filter((o) => o.status === 'failed');
	if (unlinked.length === 0 && failed.length === 0) {
		return {
			title: made === 1 ? `Added ${outcomes[0].candidate.title}` : `Added ${made} items`,
			ok: true
		};
	}
	const parts = [
		made > 0 ? `${made} added and matched` : null,
		unlinked.length > 0 ? `${unlinked.length} added but not matched to its record` : null,
		failed.length > 0 ? `${failed.length} not added` : null
	].filter(Boolean);
	const first = [...unlinked, ...failed][0];
	return {
		title: parts.join(', '),
		description: first && 'message' in first ? first.message : undefined,
		ok: false
	};
}
