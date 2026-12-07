// Words and small rules for acting on several of an item's files at once (#1209).

/** The heading of the selection bar. */
export function selectionLabel(count: number): string {
	return count === 0 ? 'Select files' : `${count} selected`;
}

const files = (count: number) => (count === 1 ? '1 file' : `${count} files`);

/** What the confirmation asks before several files are deleted. */
export function deleteQuestion(count: number): string {
	return `Delete ${files(count)}?`;
}

/** What the toast says once a bulk delete has run, and whether it all worked. */
export function deleteOutcome(total: number, failed: number): { ok: boolean; text: string } {
	if (failed === 0) return { ok: true, text: `Deleted ${files(total)}` };
	if (failed === total) return { ok: false, text: "Couldn't delete the files" };
	return { ok: false, text: `Deleted ${total - failed} of ${files(total)}` };
}

export const FILES_OPEN_KEY = 'menagerist:media-files-open';

/** Whether the Files section starts open, from what was remembered: open unless closed. */
export function filesOpenFrom(stored: string | null): boolean {
	return stored !== 'closed';
}
