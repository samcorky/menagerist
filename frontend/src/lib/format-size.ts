/** A byte count in the largest unit that keeps it above one, such as `1.5 GiB`. */
export function formatSize(bytes: number): string {
	const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
	let size = bytes;
	let index = 0;
	// Compared as it will be shown, so 1023.99 KiB reads 1.0 MiB and not 1024.0 KiB.
	while (Number(size.toFixed(1)) >= 1024 && index < units.length - 1) {
		size /= 1024;
		index += 1;
	}
	return index === 0 ? `${size} B` : `${size.toFixed(1)} ${units[index]}`;
}
