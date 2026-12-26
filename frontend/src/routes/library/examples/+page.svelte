<script lang="ts">
	import Page from '$lib/components/page.svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { Check } from '@lucide/svelte';
	import { tick, untrack } from 'svelte';
	import { toast } from 'svelte-sonner';
	import {
		installExamplePack,
		listExamplePacks,
		planExamplePackInstall,
		uninstallExamplePack,
		type ExamplePackResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { delayedLoading } from '$lib/delayed-loading.svelte.js';
	import {
		addBlockedReason,
		addOnNote,
		linksNote,
		removeBlockedReason,
		describeCounts,
		describeInstall,
		describeRemoval,
		groupKept,
		invalidateExampleIds,
		reasonLabel
	} from '$lib/examples';
	import BackButton from '$lib/components/back-button.svelte';
	import ConfirmDialog from '$lib/components/confirm-dialog.svelte';
	import PlanPreviewDialog from '$lib/components/plan-preview-dialog.svelte';
	import type { ImportPlan } from '$lib/import-plan';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import { offlineController } from '$lib/offline.svelte.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';

	let packs = $state<ExamplePackResponse[]>([]);
	let loading = $state(true);
	let loadFailed = $state(false);
	let busyId = $state<string | null>(null);
	let confirmPack = $state<ExamplePackResponse | null>(null);
	// The set being looked at before it is added, and what adding it would do.
	let previewPack = $state<ExamplePackResponse | null>(null);
	let plan = $state<ImportPlan | null>(null);
	let planLoading = $state(false);
	let planError = $state<string | null>(null);
	let keptNotes = $state<Record<string, { reason: string; count: number }[]>>({});
	let buttons: Record<string, HTMLElement | null> = {};

	// §13a: don't flash a skeleton for loads under 300ms
	const loadingDisplay = delayedLoading();
	$effect(() => {
		loadingDisplay.set(loading);
	});

	const isInstalled = (pack: ExamplePackResponse) => pack.installation?.status === 'installed';

	async function load() {
		loading = true;
		loadFailed = false;
		const result = await listExamplePacks();
		if (result.error || !result.data) {
			loadFailed = true;
		} else {
			packs = result.data;
		}
		loading = false;
	}

	$effect(() => {
		void load();
	});

	// Coming back online, or Retry in the banner, reloads a list that had failed.
	$effect(() => {
		void offlineController.retryCount;
		untrack(() => {
			if (loadFailed) void load();
		});
	});

	async function refreshPacks() {
		const refreshed = await listExamplePacks();
		if (refreshed.data) packs = refreshed.data;
	}

	async function preview(pack: ExamplePackResponse) {
		previewPack = pack;
		plan = null;
		planError = null;
		planLoading = true;
		const result = await planExamplePackInstall({ path: { pack_id: pack.id } });
		// The preview may have been closed, or another set chosen, while this loaded.
		if (previewPack?.id !== pack.id) return;
		planLoading = false;
		if (result.error || !result.data) {
			planError = errorMessage(result.error);
			return;
		}
		plan = result.data;
		// A plan that cannot go ahead may mean this page is stale, so show the truth.
		if (!result.data.ready) await refreshPacks();
	}

	function closePreview(open: boolean) {
		if (open || busyId) return;
		const id = previewPack?.id;
		previewPack = null;
		if (id) void tick().then(() => buttons[id]?.focus());
	}

	async function install(pack: ExamplePackResponse) {
		previewPack = null;
		busyId = pack.id;
		keptNotes = {};
		const result = await installExamplePack({ path: { pack_id: pack.id } });
		if (result.error || !result.data) {
			if (result.response?.status === 409) {
				toast.error("Couldn't add these examples", { description: errorMessage(result.error) });
				await refreshPacks();
			} else {
				const { title, description } = networkAwareError(result);
				toast.error(title, {
					description,
					action: { label: 'Try again', onClick: () => void install(pack) }
				});
			}
		} else {
			invalidateExampleIds();
			const refreshed = await listExamplePacks();
			if (refreshed.data) packs = refreshed.data;
			toast.success(describeInstall(result.data), {
				action: { label: 'View items', onClick: () => void goto(resolve('/items')) }
			});
		}
		busyId = null;
	}

	async function remove() {
		const pack = confirmPack;
		if (!pack) return;
		busyId = pack.id;
		keptNotes = {};
		const result = await uninstallExamplePack({ path: { pack_id: pack.id } });
		busyId = null;
		if (result.error || !result.data) {
			if (result.response?.status === 409) {
				toast.error("Couldn't remove these examples", { description: errorMessage(result.error) });
				confirmPack = null;
				await refreshPacks();
				return;
			}
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		confirmPack = null;
		invalidateExampleIds();
		toast.success(describeRemoval(result.data));
		const refreshed = await listExamplePacks();
		if (refreshed.data) packs = refreshed.data;
		if (result.data.kept.length > 0) keptNotes = { [pack.id]: groupKept(result.data.kept) };
		await tick();
		buttons[pack.id]?.focus();
	}

	function closeConfirm(open: boolean) {
		if (open || busyId) return;
		const id = confirmPack?.id;
		confirmPack = null;
		if (id) void tick().then(() => buttons[id]?.focus());
	}
</script>

<svelte:head>
	<title>Examples - Menagerist</title>
</svelte:head>

<Page width="form" class="gap-6">
	<div>
		<BackButton peer fallback={resolve('/settings')} />
		<h1 class="mt-2 font-heading text-3xl font-semibold tracking-tight">Examples</h1>
		<p class="mt-1 text-muted-foreground">
			Try Menagerist with some ready-made items. Remove them whenever you like.
		</p>
	</div>

	{#if loadingDisplay.show}
		<div class="grid gap-4">
			{#each [1, 2] as s (s)}
				<div class="h-32 animate-pulse rounded-xl bg-muted"></div>
			{/each}
		</div>
	{:else if !loading && loadFailed}
		<LoadFailed what="the examples" onretry={() => void load()} />
	{:else if !loading && packs.length === 0}
		<p class="text-sm text-muted-foreground">There are no examples available right now.</p>
	{:else if !loading}
		<div class="grid gap-4">
			{#each packs as pack (pack.id)}
				{const installed = $derived(isInstalled(pack))}
				{const busy = $derived(busyId === pack.id)}
				{const note = $derived(addOnNote(pack))}
				{const linksLine = $derived(linksNote(pack))}
				{const blocked = $derived(
					installed ? removeBlockedReason(pack) : addBlockedReason(pack, packs)
				)}
				<Card.Root>
					<Card.Header>
						<Card.Title>{pack.name}</Card.Title>
						<Card.Description>{pack.description}</Card.Description>
					</Card.Header>
					<Card.Content class="text-sm text-muted-foreground">
						{#if note}
							<p class="mb-1">{note}</p>
						{/if}
						{#if linksLine}
							<p class="mb-1">{linksLine}</p>
						{/if}
						{describeCounts(pack.counts)}
						{#if keptNotes[pack.id]}
							<ul class="mt-3 list-disc space-y-1 pl-5">
								{#each keptNotes[pack.id] as kept (kept.reason)}
									<li>
										{kept.count}
										{kept.count === 1 ? 'item was' : 'items were'} kept because {reasonLabel(
											kept.reason
										)}.
									</li>
								{/each}
							</ul>
						{/if}
					</Card.Content>
					<Card.Footer class="flex flex-wrap items-center gap-3">
						{#if installed}
							<span class="flex items-center gap-1 text-sm text-muted-foreground">
								<Check class="size-4" />
								Added
							</span>
							<Button
								variant="outline"
								disabled={busy || blocked !== null}
								class="pointer-coarse:min-h-11"
								aria-describedby={blocked ? `blocked-${pack.id}` : undefined}
								aria-label="Remove {pack.name}"
								bind:ref={() => buttons[pack.id] ?? null, (el) => (buttons[pack.id] = el)}
								onclick={() => (confirmPack = pack)}
							>
								Remove
							</Button>
						{:else}
							<Button
								disabled={busy || blocked !== null}
								class="pointer-coarse:min-h-11"
								aria-describedby={blocked ? `blocked-${pack.id}` : undefined}
								aria-label="Add {pack.name}"
								bind:ref={() => buttons[pack.id] ?? null, (el) => (buttons[pack.id] = el)}
								onclick={() => void preview(pack)}
							>
								{#if busy}
									<Spinner class="size-4" />
									Adding...
								{:else}
									Add examples
								{/if}
							</Button>
						{/if}
						{#if blocked}
							<p id="blocked-{pack.id}" class="text-sm text-muted-foreground">{blocked}</p>
						{/if}
					</Card.Footer>
				</Card.Root>
			{/each}
		</div>
	{/if}
</Page>

<PlanPreviewDialog
	open={previewPack !== null}
	title={previewPack ? `Add ${previewPack.name}` : 'Add examples'}
	{plan}
	loading={planLoading}
	error={planError}
	onOpenChange={closePreview}
	onConfirm={() => previewPack && void install(previewPack)}
/>

<ConfirmDialog
	open={confirmPack !== null}
	title="Remove these examples?"
	description={confirmPack?.installation
		? `This removes ${describeCounts(confirmPack.installation.counts)}. Anything you've changed or connected to your own items will be kept.`
		: undefined}
	busy={busyId !== null}
	busyLabel="Removing..."
	confirmLabel="Remove"
	onOpenChange={closeConfirm}
	onConfirm={() => void remove()}
/>
