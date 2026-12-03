// A source's details for one record (a year, a runtime, a director, an overview) take a line
// each as the source sends them, which makes a card tall on a phone. Short ones run together.

/** A detail longer than this keeps a line of its own: it reads as a sentence, not a fact. */
const SHORT = 40;
const JOIN = ' · ';

/** The details as lines to show: short ones in a row share a line, a long one stands alone. */
export function recordLines(details: readonly string[]): string[] {
	const lines: string[] = [];
	let run: string[] = [];
	for (const raw of details) {
		const detail = raw.trim();
		if (!detail) continue;
		if (detail.length > SHORT) {
			if (run.length) lines.push(run.join(JOIN));
			run = [];
			lines.push(detail);
		} else {
			run.push(detail);
		}
	}
	if (run.length) lines.push(run.join(JOIN));
	return lines;
}
