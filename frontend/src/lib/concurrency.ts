/** Run `worker` over `items`, at most `limit` at a time, and resolve when all are done. */
export async function runWithConcurrency<T>(
	items: T[],
	limit: number,
	worker: (item: T, index: number) => Promise<void>
): Promise<void> {
	let nextIndex = 0;
	async function runNext(): Promise<void> {
		while (nextIndex < items.length) {
			const index = nextIndex;
			nextIndex += 1;
			await worker(items[index], index);
		}
	}
	const poolSize = Math.min(limit, items.length);
	await Promise.all(Array.from({ length: poolSize }, () => runNext()));
}
