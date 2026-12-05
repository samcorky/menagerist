import type { ChoiceOfferResponse, NewChoiceRequest } from '$lib/api/client';
import { foldText } from '$lib/fold-text';

// Values a source gives that a choice field does not offer, to add as choices from a review. The
// server finds them, and adds one only when asked and a value using it is applied.

export type ChoiceRow = {
	target: string;
	value: string;
	/** The sources that give it; none for one already added, which the server no longer offers. */
	providers: string[];
	added: boolean;
};

const keyOf = (choice: { target: string; value: string }) =>
	`${choice.target}\n${foldText(choice.value)}`;

/** The offers, each value once, with those already added kept, in an order adding cannot change. */
export function choiceRows(
	offers: readonly ChoiceOfferResponse[],
	added: readonly NewChoiceRequest[]
): ChoiceRow[] {
	const rows = new Map<string, ChoiceRow>();
	for (const choice of added) {
		rows.set(keyOf(choice), { ...choice, providers: [], added: true });
	}
	for (const { target, value, provider } of offers) {
		const key = keyOf({ target, value });
		const row = rows.get(key) ?? { target, value, providers: [], added: false };
		if (!row.providers.includes(provider)) row.providers.push(provider);
		rows.set(key, row);
	}
	return [...rows.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([, row]) => row);
}

export function withChoice(
	added: readonly NewChoiceRequest[],
	choice: NewChoiceRequest
): NewChoiceRequest[] {
	return [...withoutChoice(added, choice), { target: choice.target, value: choice.value }];
}

export function withoutChoice(
	added: readonly NewChoiceRequest[],
	choice: NewChoiceRequest
): NewChoiceRequest[] {
	return added.filter((other) => keyOf(other) !== keyOf(choice));
}
