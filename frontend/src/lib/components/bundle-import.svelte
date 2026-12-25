<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { toast } from 'svelte-sonner';
	import {
		deleteItemImportFile,
		getItemImportFile,
		importBundleImportFile,
		planBundleImportFile,
		type BundleFilePlanResponse,
		type ItemImportResponse
	} from '$lib/api/client';
	import { uploadErrorMessage } from '$lib/api/errors';
	import ImportResult from '$lib/components/import-result.svelte';
	import PlanPreview from '$lib/components/plan-preview.svelte';
	import ProgressPanel from '$lib/components/progress-panel.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import {
		bundleAddedText,
		confirmText,
		filesText,
		itemsToAdd,
		waitingText
	} from '$lib/csv-import';
	import { formatSize } from '$lib/format-size';
	import { resetItemTypeCache } from '$lib/palette-sources';
	import { pollProgress } from '$lib/progress';

	// Previews a file Menagerist exported and adds what is in it: a zip with pictures and files, or
	// the plain JSON. The file says which item types, fields and connections it holds, so there is
	// nothing to match, unlike a CSV. The page has uploaded it; from here it is this component's, which
	// removes it if it is not used, and follows its import on the server until it ends.
	let {
		fileId,
		onBack,
		onGone
	}: {
		fileId: string;
		onBack: () => void;
		/** The import ended and its file with it, so another has to be chosen. */
		onGone: () => void;
	} = $props();

	let loading = $state(true);
	let plan = $state<BundleFilePlanResponse | null>(null);
	let error = $state<string | null>(null);
	let busy = $state(false);
	let running = $state<ItemImportResponse | null>(null);
	// Adding has been asked for, so the file may be the server's even if no answer came.
	let asked = false;

	// Leaving before adding the items removes the uploaded copy; once queued it is the server's.
	onDestroy(() => {
		if (!asked) void deleteItemImportFile({ path: { file_id: fileId } });
	});

	onMount(async () => {
		const result = await planBundleImportFile({ path: { file_id: fileId } });
		loading = false;
		if (result.error || !result.data) error = uploadErrorMessage(result);
		else plan = result.data;
	});

	async function add() {
		if (busy) return;
		busy = true;
		asked = true;
		const result = await importBundleImportFile({ path: { file_id: fileId } });
		busy = false;
		if (result.data) {
			running = result.data;
			return;
		}
		// Asked twice, as when the first answer was lost, the server says it is already on its way.
		const current = await getItemImportFile({ path: { file_id: fileId } });
		if (current.data && current.data.status !== 'uploaded') {
			running = current.data;
			return;
		}
		if (current.data) asked = false;
		toast.error("Couldn't add the items", { description: uploadErrorMessage(result) });
	}

	// Its own value, so an answer that changes only the progress does not start the polling again.
	const followed = $derived(
		running?.status === 'queued' || running?.status === 'running' ? running.id : null
	);
	$effect(() => {
		const id = followed;
		if (!id) return;
		return pollProgress(
			async () => (await getItemImportFile({ path: { file_id: id } })).data ?? null,
			(latest) => {
				if (latest) running = latest;
			}
		);
	});

	$effect(() => {
		if (running?.status !== 'succeeded' || !running.result) return;
		// The file can bring item types the session has not listed yet.
		resetItemTypeCache();
		// Files that were left out are listed here first.
		if (running.result.files_refused) return;
		toast.success(bundleAddedText(running.result));
		void goto(resolve('/items'));
	});

	const items = $derived(plan ? itemsToAdd(plan) : 0);
	// A blocked file adds nothing, so only what is in the way is listed.
	const shown = $derived(
		plan && !plan.ready
			? { ...plan, entities: plan.entities.filter((e) => e.action === 'conflict') }
			: plan
	);
</script>

{#if running?.status === 'failed'}
	<div class="space-y-1" role="alert">
		<p class="text-sm font-medium">The items couldn't be added</p>
		<p class="text-sm text-muted-foreground">{running.failure}</p>
	</div>
	<div class="flex justify-end">
		<Button class="pointer-coarse:h-11" onclick={onGone}>Choose a file</Button>
	</div>
{:else if running?.status === 'succeeded' && running.result}
	<ImportResult result={running.result} text={bundleAddedText(running.result)} />
{:else if running}
	<ProgressPanel
		snapshot={running.status === 'running' ? (running.progress ?? null) : null}
		label="Adding the items"
		fallback={running.status === 'queued' ? waitingText(running.ahead) : 'Starting…'}
	/>
	<p class="text-sm text-muted-foreground">You can leave this page; the items are still added.</p>
{:else}
	{#if plan?.ready && plan.files > 0}
		<p class="text-sm">
			Comes with {filesText(plan.files)} ({formatSize(plan.files_size)}).
		</p>
	{/if}
	<PlanPreview
		plan={shown}
		{loading}
		{busy}
		{error}
		confirmLabel={items > 0 ? confirmText(items, 0, 0) : 'Import'}
		cancelLabel="Back"
		onCancel={onBack}
		onConfirm={add}
	/>
{/if}
