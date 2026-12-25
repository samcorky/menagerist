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
		uploadItemImportFile,
		type BundleFilePlanResponse,
		type ItemImportResponse
	} from '$lib/api/client';
	import { uploadErrorMessage } from '$lib/api/errors';
	import PlanPreview from '$lib/components/plan-preview.svelte';
	import ProgressPanel from '$lib/components/progress-panel.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import {
		bundleAddedText,
		confirmText,
		filesText,
		itemsToAdd,
		menageristFileType,
		waitingText
	} from '$lib/csv-import';
	import { formatSize } from '$lib/format-size';
	import { resetItemTypeCache } from '$lib/palette-sources';
	import { pollProgress } from '$lib/progress';

	// Previews a file Menagerist exported and adds what is in it: a zip with pictures and files, or
	// the plain JSON. The file says which item types, fields and connections it holds, so there is
	// nothing to match, unlike a CSV. It is uploaded once and imported on the server, which this
	// follows until it ends.
	let {
		file,
		onBack,
		onGone
	}: {
		file: File;
		onBack: () => void;
		/** The import ended and its file with it, so another has to be chosen. */
		onGone: () => void;
	} = $props();

	let fileId: string | null = null;
	let uploading = $state(true);
	let loading = $state(true);
	let plan = $state<BundleFilePlanResponse | null>(null);
	let error = $state<string | null>(null);
	let busy = $state(false);
	let running = $state<ItemImportResponse | null>(null);
	let left = false;
	// Adding has been asked for, so the file may be the server's even if no answer came.
	let asked = false;

	function discard(id: string) {
		void deleteItemImportFile({ path: { file_id: id } });
	}

	// Leaving before adding the items removes the uploaded copy; once queued it is the server's.
	onDestroy(() => {
		left = true;
		if (fileId && !asked) discard(fileId);
	});

	onMount(async () => {
		const uploaded = await uploadItemImportFile({
			body: file,
			headers: {
				'Content-Type': menageristFileType(file) ?? 'application/zip',
				'X-Filename': encodeURIComponent(file.name)
			}
		});
		uploading = false;
		if (uploaded.error || !uploaded.data) {
			error = uploadErrorMessage(uploaded);
			loading = false;
			return;
		}
		if (left) return discard(uploaded.data.id);
		fileId = uploaded.data.id;
		const result = await planBundleImportFile({ path: { file_id: fileId } });
		loading = false;
		if (result.error || !result.data) error = uploadErrorMessage(result);
		else plan = result.data;
	});

	async function add() {
		if (busy || !fileId) return;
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

	const refused = $derived(running?.result?.refused ?? []);
	const refusedMore = $derived((running?.result?.files_refused ?? 0) - refused.length);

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
	<p class="text-sm font-medium" role="status">{bundleAddedText(running.result)}.</p>
	{#if refused.length > 0}
		<section class="space-y-1" aria-label="Files left out">
			<h3 class="text-sm font-medium">Files left out</h3>
			<p class="text-xs text-muted-foreground">Everything else was added.</p>
			<ul class="space-y-1 text-sm text-muted-foreground">
				{#each refused as entry, index (index)}
					<li class="break-words">{entry.filename} · {entry.reason}</li>
				{/each}
				{#if refusedMore > 0}
					<li>and {refusedMore.toLocaleString('en-GB')} more</li>
				{/if}
			</ul>
		</section>
	{/if}
	<div class="flex justify-end">
		<Button class="pointer-coarse:h-11" href={resolve('/items')}>Go to my items</Button>
	</div>
{:else if running}
	<ProgressPanel
		snapshot={running.status === 'running' ? (running.progress ?? null) : null}
		label="Adding the items"
		fallback={running.status === 'queued' ? waitingText(running.ahead) : 'Starting…'}
	/>
	<p class="text-sm text-muted-foreground">You can leave this page; the items are still added.</p>
{:else if uploading}
	<p class="py-4 text-center text-sm text-muted-foreground" role="status">
		Uploading {file.name} ({formatSize(file.size)})…
	</p>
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
