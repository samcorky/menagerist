<script lang="ts">
	import ConfirmDialog from '$lib/components/confirm-dialog.svelte';
	import { downloadBundle, type PresetBundle } from '$lib/preset-packs';

	// Asked before a file whose places were rounded is saved, so that nobody sends one on
	// thinking it holds the exact places.
	let {
		pending,
		onClose
	}: { pending: { bundle: PresetBundle; filename: string } | null; onClose: () => void } = $props();
</script>

<ConfirmDialog
	open={pending !== null}
	title="Download with rounded places?"
	description="Some location fields show places less precisely, so this file holds rounded places without their names. Your own items keep the exact ones."
	confirmLabel="Download"
	destructive={false}
	onOpenChange={(open) => !open && onClose()}
	onConfirm={() => {
		if (pending) downloadBundle(pending.bundle, pending.filename);
		onClose();
	}}
/>
