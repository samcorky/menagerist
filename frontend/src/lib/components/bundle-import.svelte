<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { toast } from 'svelte-sonner';
	import { importBundle, planBundleImport } from '$lib/api/client';
	import { errorMessage } from '$lib/api/errors';
	import PlanPreview from '$lib/components/plan-preview.svelte';
	import { addedByPlan, confirmText, itemsToAdd } from '$lib/csv-import';
	import type { ImportPlan } from '$lib/import-plan';
	import { resetItemTypeCache } from '$lib/palette-sources';
	import { parseBundleText, type PresetBundle } from '$lib/preset-packs';

	// Previews a file Menagerist exported and adds what is in it. The file says which item types,
	// fields and connections it holds, so there is nothing to match, unlike a CSV.
	let { file, onBack }: { file: File; onBack: () => void } = $props();

	let bundle: PresetBundle | null = null;
	let plan = $state<ImportPlan | null>(null);
	let loading = $state(true);
	let error = $state<string | null>(null);
	let busy = $state(false);

	const failure = (cause: unknown) =>
		cause instanceof Error ? cause.message : errorMessage(cause);

	onMount(async () => {
		try {
			bundle = parseBundleText(await file.text());
			const result = await planBundleImport({ body: bundle });
			if (result.error || !result.data) throw result.error;
			plan = result.data;
		} catch (cause) {
			error = failure(cause);
		} finally {
			loading = false;
		}
	});

	async function add() {
		if (busy || !bundle || !plan) return;
		busy = true;
		try {
			const result = await importBundle({ body: bundle });
			if (result.error || !result.data) throw result.error;
			// The file can bring item types the session has not listed yet.
			resetItemTypeCache();
			toast.success(addedByPlan(plan));
			await goto(resolve('/items'));
		} catch (cause) {
			toast.error("Couldn't import", { description: failure(cause) });
		} finally {
			busy = false;
		}
	}

	const items = $derived(plan ? itemsToAdd(plan) : 0);
</script>

<PlanPreview
	{plan}
	{loading}
	{busy}
	{error}
	confirmLabel={items > 0 ? confirmText(items, 0, 0) : 'Import'}
	busyLabel="Importing…"
	cancelLabel="Back"
	onCancel={onBack}
	onConfirm={add}
/>
