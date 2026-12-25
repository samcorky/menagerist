<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { toast } from 'svelte-sonner';
	import { importBundle, planBundleImport } from '$lib/api/client';
	import { uploadErrorMessage } from '$lib/api/errors';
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

	let left = false;
	onDestroy(() => (left = true));

	onMount(async () => {
		try {
			bundle = parseBundleText(await file.text());
		} catch (cause) {
			error = cause instanceof Error ? cause.message : "This file couldn't be read.";
			loading = false;
			return;
		}
		const result = await planBundleImport({ body: bundle });
		loading = false;
		if (result.error || !result.data) error = uploadErrorMessage(result);
		else plan = result.data;
	});

	async function add() {
		if (busy || !bundle || !plan) return;
		busy = true;
		const result = await importBundle({ body: bundle });
		busy = false;
		if (!result.response) {
			// The server may have carried on, and adding the file again would add it all twice.
			plan = null;
			error =
				'The connection was lost, so the import may or may not have finished. Look at your items before you import this file again.';
			return;
		}
		if (result.error || !result.data) {
			toast.error("Couldn't import", { description: uploadErrorMessage(result) });
			return;
		}
		// The file can bring item types the session has not listed yet.
		resetItemTypeCache();
		toast.success(addedByPlan(plan));
		// Someone who has moved on to another page stays there.
		if (!left) await goto(resolve('/items'));
	}

	const items = $derived(plan ? itemsToAdd(plan) : 0);
	// A blocked file adds nothing, so only what is in the way is listed.
	const shown = $derived(
		plan && !plan.ready
			? { ...plan, entities: plan.entities.filter((e) => e.action === 'conflict') }
			: plan
	);
</script>

<PlanPreview
	plan={shown}
	{loading}
	{busy}
	{error}
	confirmLabel={items > 0 ? confirmText(items, 0, 0) : 'Import'}
	busyLabel="Importing…"
	cancelLabel="Back"
	onCancel={onBack}
	onConfirm={add}
/>
