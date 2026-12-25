<script lang="ts">
	import { untrack } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { planBundleArchive, type ExportArchivePlanResponse } from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import RoundedDownloadDialog from '$lib/components/rounded-download-dialog.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { filesText } from '$lib/csv-import';
	import { formatSize } from '$lib/format-size';
	import {
		archiveFilename,
		downloadBundle,
		exportArchive,
		exportFile,
		presetFilename,
		roundsPlaces,
		saveBlob,
		type ExportRequest,
		type PresetBundle
	} from '$lib/preset-packs';

	// Saves items as a file that imports again. Set `request` to begin. Items with no pictures or
	// files are saved at once; otherwise this asks whether the files should come too.
	let {
		request = $bindable(null),
		busy = $bindable(false)
	}: {
		request?: ExportRequest | null;
		/** Something is being counted, made or downloaded. */
		busy?: boolean;
	} = $props();

	let plan = $state<ExportArchivePlanResponse | null>(null);
	let keepLocation = $state(false);
	let making: AbortController | null = null;
	let rounded = $state<{ bundle: PresetBundle; filename: string } | null>(null);

	$effect(() => {
		if (request) untrack(begin);
	});

	function end() {
		plan = null;
		request = null;
	}

	/** Close, and stop a zip that is on its way: it can be large, and nobody wants it now. */
	function cancel() {
		making?.abort();
		end();
	}

	/** Run one step, saying what went wrong if it fails. */
	async function step(work: () => Promise<void>) {
		busy = true;
		try {
			await work();
		} catch (error) {
			if (making?.signal.aborted) return;
			const description = error instanceof Error ? error.message : 'Something went wrong.';
			toast.error("Couldn't export", { description });
			end();
		} finally {
			busy = false;
			making = null;
		}
	}

	const begin = () =>
		step(async () => {
			const result = await planBundleArchive({ body: request!.body });
			if (result.error || !result.data) {
				const { title, description } = networkAwareError(result);
				throw new Error(description ?? title);
			}
			keepLocation = false;
			if (result.data.files === 0) await saveDetails();
			else plan = result.data;
		});

	async function saveDetails() {
		const { body, name } = request!;
		const bundle = await exportFile(body);
		const filename = presetFilename(name);
		// The dialog, when there was one, has said so already.
		if (!plan && roundsPlaces(bundle)) rounded = { bundle, filename };
		else downloadBundle(bundle, filename);
		end();
	}

	const saveEverything = () =>
		step(async () => {
			const { body, name } = request!;
			making = new AbortController();
			const { signal } = making;
			const blob = await exportArchive(body, { keepLocation, signal });
			saveBlob(blob, archiveFilename(name));
			end();
		});
</script>

<ResponsiveDialog.Root open={plan !== null} onOpenChange={(open) => !open && cancel()}>
	<ResponsiveDialog.Content title="Export pictures and files too?" size="sm">
		<ResponsiveDialog.Description>
			Either file can be imported again from the Items page.
			{#if plan?.rounds_places}
				Some location fields show places less precisely, so the file holds rounded places without
				their names. Your own items keep the exact ones.
			{/if}
		</ResponsiveDialog.Description>
		{#if plan}
			<div class="mt-4 space-y-3">
				<Button
					type="button"
					variant={plan.problem ? 'outline' : 'default'}
					class="h-auto w-full flex-col items-start gap-1 py-3 text-left whitespace-normal pointer-coarse:min-h-11"
					disabled={busy || !!plan.problem}
					onclick={saveEverything}
				>
					<span class="font-medium">With pictures and files</span>
					<span
						class={[
							'text-sm font-normal',
							plan.problem ? 'text-muted-foreground' : 'text-primary-foreground/80'
						]}
					>
						{plan.problem ??
							`A zip with ${filesText(plan.files)} (${formatSize(plan.files_size)}).`}
					</span>
				</Button>
				{#if !plan.problem}
					<div class="flex items-start gap-2 px-1 pointer-coarse:min-h-11">
						<Checkbox
							id="export-keep-location"
							class="mt-0.5"
							checked={keepLocation}
							disabled={busy}
							onCheckedChange={(on) => (keepLocation = on === true)}
						/>
						<label for="export-keep-location" class="flex flex-col text-sm">
							Keep where photos were taken
							<span class="text-xs text-muted-foreground">
								Photos can hold the place they were taken, such as your home. It is left out of the
								file unless you tick this.
							</span>
						</label>
					</div>
				{/if}
				<Button
					type="button"
					variant="outline"
					class="h-auto w-full flex-col items-start gap-1 py-3 text-left whitespace-normal pointer-coarse:min-h-11"
					disabled={busy}
					onclick={() => step(saveDetails)}
				>
					<span class="font-medium">Details only</span>
					<span class="text-sm font-normal text-muted-foreground">
						A small file with the fields, types and connections.
					</span>
				</Button>
			</div>
		{/if}
		<ResponsiveDialog.Footer>
			{#if busy}
				<p class="mr-auto self-center text-sm text-muted-foreground" role="status">
					Preparing the file…
				</p>
			{/if}
			<Button type="button" variant="outline" class="pointer-coarse:h-11" onclick={cancel}>
				Cancel
			</Button>
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
<RoundedDownloadDialog pending={rounded} onClose={() => (rounded = null)} />
