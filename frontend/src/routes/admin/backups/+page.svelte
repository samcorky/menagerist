<script lang="ts">
	import Page from '$lib/components/page.svelte';
	import { resolve } from '$app/paths';
	import { tick, untrack } from 'svelte';
	import { toast } from 'svelte-sonner';
	import {
		Plus,
		Upload,
		Download,
		RefreshCw,
		ShieldCheck,
		Trash2,
		Check,
		CircleAlert,
		Eraser,
		X
	} from '@lucide/svelte';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import {
		client,
		createBackup,
		listBackups,
		uploadBackup,
		verifyBackup,
		deleteBackup,
		pruneBackups,
		type BackupResponse,
		type PruneResponse,
		type BackupSort,
		type VerificationResponse
	} from '$lib/api/client';
	import { PAGE_LIMIT, readPages } from '$lib/paging';
	import { nextSort, sortQuery, type TableSort } from '$lib/table-sort';
	import { networkAwareError, uploadErrorMessage } from '$lib/api/errors';
	import { auth } from '$lib/auth.svelte.js';
	import { formatDateTime } from '$lib/format-date';
	import BackButton from '$lib/components/back-button.svelte';
	import ListTable from '$lib/components/list-table.svelte';
	import FileDrop from '$lib/components/file-drop.svelte';
	import { offlineController } from '$lib/offline.svelte.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import * as Table from '$lib/components/ui/table/index.js';

	const canRead = $derived(auth.can('backup:archive:read'));
	const canCreate = $derived(auth.can('backup:archive:create'));
	const canDelete = $derived(auth.can('backup:archive:delete'));
	let backups = $state.raw<BackupResponse[]>([]);
	// The server sorts, so the list is read again in the new order.
	let sort = $state<TableSort<BackupSort> | null>(null);
	let loading = $state(true);
	let loadFailed = $state(false);
	let busy = $state<string | null>(null);
	let label = $state('manual');
	let createOpen = $state(false);
	let createError = $state<string | null>(null);
	let uploadOpen = $state(false);
	let file = $state<File | null>(null);
	let uploadError = $state<string | null>(null);
	let deleteTarget = $state<BackupResponse | null>(null);
	let deleteError = $state<string | null>(null);
	let clearOpen = $state(false);
	// What clearing out would delete, read before anything is: null while it is being read.
	let clearPreview = $state<PruneResponse | null>(null);
	let clearError = $state<string | null>(null);
	let clearChanged = $state(false);
	// Names the backups the preview listed; deleting goes ahead only while it still matches.
	let clearTag: string | null = null;
	const clearing = $derived(
		clearPreview ? backups.filter((b) => clearPreview?.deleted.includes(b.id)) : []
	);
	let reports = $state<Record<string, VerificationResponse>>({});
	let rowErrors = $state<Record<string, string>>({});
	let createButton = $state<HTMLButtonElement | null>(null);
	$effect(() => {
		void sort;
		if (canRead) untrack(() => void load());
		else loading = false;
	});
	// Coming back online, or Retry in the banner, reloads a list that had failed.
	$effect(() => {
		void offlineController.retryCount;
		untrack(() => {
			if (loadFailed) void load();
		});
	});

	async function load() {
		loading = true;
		loadFailed = false;
		try {
			const read = await readPages((after) =>
				listBackups({ query: { after, limit: PAGE_LIMIT, ...sortQuery(sort) } })
			);
			if (!read.ok) {
				loadFailed = true;
				// A failed refresh keeps the list already shown; only an empty page shows LoadFailed.
				if (backups.length > 0) {
					const { title, description } = networkAwareError(read.failure);
					toast.error(title, { description });
				}
			} else backups = read.rows;
		} catch {
			loadFailed = true;
			if (backups.length > 0) toast.error("Couldn't refresh the backups");
		} finally {
			loading = false;
		}
	}
	async function create(event: SubmitEvent) {
		event.preventDefault();
		if (busy || !canCreate) return;
		busy = 'create';
		createError = null;
		try {
			const result = await createBackup({ body: { label: label.trim() || 'manual' } });
			if (result.error || !result.data) createError = networkAwareError(result).title;
			else {
				backups = [result.data, ...backups];
				createOpen = false;
				toast.success('Backup created');
			}
		} catch {
			createError = 'Could not create backup. Try again.';
		} finally {
			busy = null;
		}
	}
	async function upload(event: SubmitEvent) {
		event.preventDefault();
		const selectedFile = file;
		if (!selectedFile || busy || !canCreate) return;
		busy = 'upload';
		uploadError = null;
		try {
			const result = await uploadBackup({ body: selectedFile });
			if (result.error || !result.data) uploadError = uploadErrorMessage(result);
			else {
				backups = [result.data, ...backups.filter((b) => b.id !== result.data.id)];
				uploadOpen = false;
				file = null;
				toast.success('Backup uploaded');
			}
		} catch {
			uploadError = 'Could not upload backup. Check your connection and try again.';
		} finally {
			busy = null;
		}
	}
	async function verify(backup: BackupResponse) {
		if (busy) return;
		busy = backup.id;
		delete rowErrors[backup.id];
		delete reports[backup.id];
		try {
			const result = await verifyBackup({ path: { backup_id: backup.id } });
			if (result.error || !result.data) rowErrors[backup.id] = networkAwareError(result).title;
			else reports[backup.id] = result.data;
		} catch {
			rowErrors[backup.id] = 'Could not verify backup. Try again.';
		} finally {
			busy = null;
		}
	}
	async function remove() {
		if (!deleteTarget || busy || !canDelete) return;
		const id = deleteTarget.id;
		busy = 'delete';
		deleteError = null;
		try {
			const result = await deleteBackup({ path: { backup_id: id } });
			if (result.error) deleteError = networkAwareError(result).title;
			else {
				backups = backups.filter((b) => b.id !== id);
				deleteTarget = null;
				toast.success('Backup deleted');
				busy = null;
				await tick();
				createButton?.focus();
			}
		} catch {
			deleteError = 'Could not delete backup. Try again.';
		} finally {
			busy = null;
		}
	}
	async function previewClear() {
		clearOpen = true;
		clearPreview = null;
		clearError = null;
		clearChanged = false;
		const result = await pruneBackups({ body: { dry_run: true } });
		if (result.error || !result.data) clearError = networkAwareError(result).title;
		else {
			clearTag = result.response?.headers.get('ETag') ?? null;
			clearPreview = result.data;
		}
	}
	async function clearOut() {
		if (busy || !canDelete || !clearPreview) return;
		busy = 'clear';
		clearError = null;
		try {
			// Only the backups listed go: if that has changed since, nothing is deleted.
			const result = await pruneBackups({
				body: {},
				headers: clearTag ? { 'If-Match': clearTag } : undefined
			});
			if (result.response?.status === 412) {
				busy = null;
				await load();
				await previewClear();
				clearChanged = true;
			} else if (result.error || !result.data) clearError = networkAwareError(result).title;
			else {
				const gone = result.data.deleted.length;
				clearOpen = false;
				toast.success(
					gone === 0
						? 'Nothing to clear out'
						: `Deleted ${gone} old ${gone === 1 ? 'backup' : 'backups'}, freeing ${size(result.data.freed_bytes)}`
				);
				busy = null;
				await load();
			}
		} catch {
			clearError = 'Could not clear out old backups. Try again.';
		} finally {
			busy = null;
		}
	}
	function size(bytes: number) {
		return bytes < 1048576
			? `${(bytes / 1024).toFixed(1)} KB`
			: `${(bytes / 1048576).toFixed(1)} MB`;
	}
	function downloadUrl(id: string) {
		return client.buildUrl({
			url: '/api/v1/backups/{backup_id}/download',
			path: { backup_id: id }
		});
	}
</script>

<svelte:head><title>Backups - Menagerist</title></svelte:head>

{#snippet verifyBadge(backup: BackupResponse)}
	{#if busy === backup.id}
		<Badge variant="secondary" role="status">
			<Spinner class="size-3 motion-reduce:animate-none" aria-hidden="true" />Checking
		</Badge>
	{:else if reports[backup.id]?.findings.length === 0}
		<Badge
			role="status"
			aria-label="Backup verified"
			class="border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"
		>
			<Check aria-hidden="true" />Verified
		</Badge>
	{:else if reports[backup.id] || rowErrors[backup.id]}
		<Badge variant="destructive"><CircleAlert aria-hidden="true" />Verification failed</Badge>
	{/if}
{/snippet}

{#snippet backupActions(backup: BackupResponse, compact: boolean)}
	{const height = $derived(compact ? 'h-9' : 'pointer-coarse:h-11')}
	<Button href={downloadUrl(backup.id)} download variant="default" class={height}>
		<Download class="size-4" aria-hidden="true" />Download
	</Button>
	<Button
		variant="outline"
		class={height}
		disabled={loading || busy !== null}
		onclick={() => verify(backup)}
	>
		{#if busy === backup.id}
			<Spinner class="motion-reduce:animate-none" aria-hidden="true" />
		{:else}
			<ShieldCheck class="size-4" aria-hidden="true" />
		{/if}
		{busy === backup.id ? 'Verifying...' : 'Verify'}
	</Button>
	{#if canDelete}
		<Button
			variant="destructive"
			class={height}
			disabled={loading || busy !== null}
			onclick={() => {
				deleteError = null;
				deleteTarget = backup;
			}}
		>
			<Trash2 class="size-4" aria-hidden="true" />Delete
		</Button>
	{/if}
{/snippet}

{#snippet verifyDetails(backup: BackupResponse)}
	{#if rowErrors[backup.id]}
		<Alert.Root variant="destructive">
			<Alert.Description>{rowErrors[backup.id]} Use Verify to try again.</Alert.Description>
		</Alert.Root>
	{/if}
	{#if reports[backup.id]?.findings.length}
		<Alert.Root variant="destructive">
			<Alert.Title>Backup verification failed</Alert.Title>
			<Alert.Description>
				<ul class="space-y-1">
					{#each reports[backup.id].findings as finding, index (index)}
						<li class="break-all">
							{finding.kind.replaceAll('_', ' ')}: {finding.member}{#if finding.expected}
								(expected {finding.expected}; found {finding.actual ?? 'missing'}){/if}
						</li>
					{/each}
				</ul>
			</Alert.Description>
		</Alert.Root>
	{/if}
{/snippet}

<Page width="fluid">
	<BackButton peer fallback={resolve('/admin')} />
	<div>
		<h1 class="font-heading text-3xl font-semibold tracking-tight">Backups</h1>
		<p class="mt-1 text-muted-foreground">
			Keep a complete copy of this Menagerist, including accounts, collection content and images.
		</p>
	</div>
	{#if !canRead}
		<Alert.Root>
			<Alert.Description>Only administrators can manage backups.</Alert.Description>
		</Alert.Root>
	{:else}
		<div class="flex flex-wrap gap-2">
			{#if canCreate}<Button
					bind:ref={createButton}
					class="pointer-coarse:h-11"
					disabled={loading || busy !== null}
					onclick={() => {
						label = 'manual';
						createError = null;
						createOpen = true;
					}}
				>
					<Plus class="size-4" aria-hidden="true" />Create backup
				</Button>{/if}
			{#if canCreate}<Button
					variant="outline"
					class="pointer-coarse:h-11"
					disabled={loading || busy !== null}
					onclick={() => {
						uploadError = null;
						uploadOpen = true;
					}}
				>
					<Upload class="size-4" aria-hidden="true" />Upload backup
				</Button>{/if}
			{#if canDelete}<Button
					variant="outline"
					class="pointer-coarse:h-11"
					disabled={loading || busy !== null}
					onclick={previewClear}
				>
					<Eraser class="size-4" aria-hidden="true" />Clear out old backups
				</Button>{/if}
			<Button
				variant="outline"
				class="pointer-coarse:h-11"
				disabled={loading || busy !== null}
				onclick={load}
			>
				<RefreshCw class="size-4" aria-hidden="true" />Refresh
			</Button>
		</div>
		<ListTable
			label="Backups"
			what="the backups"
			columns={[
				{ label: 'Backup', sortKey: 'label' },
				{ label: 'Created', sortKey: 'created_at' },
				{ label: 'Size', sortKey: 'size' },
				{ label: 'Versions' },
				{ label: 'Actions', end: true }
			]}
			rows={backups}
			rowKey={(backup) => backup.id}
			{loading}
			failed={loadFailed && !loading && backups.length === 0}
			onretry={() => void load()}
			empty="No backups yet. Create a backup to keep a copy of this Menagerist."
			{sort}
			onsort={(key) => (sort = nextSort(sort, key as BackupSort))}
			skeletonClass="h-40"
		>
			{#snippet row(backup)}
				<Table.Row>
					<Table.Cell class="max-w-xs">
						<div class="flex flex-wrap items-center gap-2">
							<span class="font-medium break-words">{backup.label}</span>
							{@render verifyBadge(backup)}
						</div>
					</Table.Cell>
					<Table.Cell class="text-muted-foreground">
						<time datetime={backup.created_at} title={formatDateTime(backup.created_at).utc}>
							{formatDateTime(backup.created_at).local}
						</time>
					</Table.Cell>
					<Table.Cell class="text-muted-foreground">{size(backup.size)}</Table.Cell>
					<Table.Cell class="max-w-48 text-xs text-muted-foreground">
						<div class="break-all">App {backup.app_version}</div>
						<div class="break-all">Database {backup.alembic_revision}</div>
					</Table.Cell>
					<Table.Cell>
						<div class="flex flex-wrap justify-end gap-2">
							{@render backupActions(backup, true)}
						</div>
					</Table.Cell>
				</Table.Row>
				{#if rowErrors[backup.id] || reports[backup.id]?.findings.length}
					<Table.Row class="hover:bg-transparent">
						<Table.Cell colspan={5} class="pt-0">
							{@render verifyDetails(backup)}
						</Table.Cell>
					</Table.Row>
				{/if}
			{/snippet}
			{#snippet card(backup)}
				<Card.Root>
					<Card.Header>
						<div class="flex flex-wrap items-center gap-2">
							<Card.Title class="min-w-0 break-words">{backup.label}</Card.Title>
							{@render verifyBadge(backup)}
						</div>
						<Card.Description>
							<time datetime={backup.created_at} title={formatDateTime(backup.created_at).utc}>
								{formatDateTime(backup.created_at).local}
							</time>
							- {size(backup.size)}
						</Card.Description>
					</Card.Header>
					<Card.Content class="space-y-4">
						<dl class="grid gap-2 text-sm sm:grid-cols-2">
							<div>
								<dt class="text-muted-foreground">App version</dt>
								<dd class="break-all">{backup.app_version}</dd>
							</div>
							<div>
								<dt class="text-muted-foreground">Database version</dt>
								<dd class="break-all">{backup.alembic_revision}</dd>
							</div>
						</dl>
						<div class="flex flex-wrap gap-2">
							{@render backupActions(backup, false)}
						</div>
						{@render verifyDetails(backup)}
					</Card.Content>
				</Card.Root>
			{/snippet}
		</ListTable>
	{/if}
</Page>

<ResponsiveDialog.Root
	open={uploadOpen}
	onOpenChange={(open) => {
		if (!busy) uploadOpen = open;
	}}
>
	<ResponsiveDialog.Content title="Upload backup">
		<ResponsiveDialog.Description>
			Uploading stores an archive for later recovery. It does not replace any current content.
		</ResponsiveDialog.Description>
		<form onsubmit={upload} class="mt-4 space-y-4">
			<div class="space-y-2">
				<Label for="backup-archive">Backup archive</Label>
				<FileDrop
					id="backup-archive"
					multiple={false}
					accept=".tar.gz,.gz,application/gzip"
					disabled={loading || busy !== null}
					onFiles={(selected) => (file = selected[0] ?? null)}
				/>
				{#if file}<p class="text-sm text-muted-foreground">{file.name}</p>{/if}
			</div>
			{#if uploadError}<Alert.Root variant="destructive">
					<Alert.Description>{uploadError}</Alert.Description>
				</Alert.Root>{/if}
			<ResponsiveDialog.Footer class="mt-0">
				<Button
					variant="outline"
					class="pointer-coarse:h-11"
					disabled={loading || busy !== null}
					onclick={() => (uploadOpen = false)}
				>
					<X class="size-4" aria-hidden="true" />Cancel
				</Button><Button
					type="submit"
					class="pointer-coarse:h-11"
					disabled={!file || busy !== null}
				>
					{#if busy === 'upload'}<Spinner
							class="motion-reduce:animate-none"
							aria-hidden="true"
						/>{:else}<Upload class="size-4" aria-hidden="true" />{/if}{busy === 'upload'
						? 'Uploading...'
						: 'Upload backup'}
				</Button>
			</ResponsiveDialog.Footer>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
<ResponsiveDialog.Root
	open={deleteTarget !== null}
	onOpenChange={(open) => {
		if (!open && !busy) deleteTarget = null;
	}}
>
	<ResponsiveDialog.Content title="Delete backup" size="sm">
		<ResponsiveDialog.Description>
			Delete "{deleteTarget?.label}"? This permanently removes the stored archive. Download a copy
			first if you need to keep it.
		</ResponsiveDialog.Description>{#if deleteError}<Alert.Root variant="destructive" class="mt-4">
				<Alert.Description>{deleteError}</Alert.Description>
			</Alert.Root>{/if}
		<ResponsiveDialog.Footer>
			<Button
				variant="outline"
				class="pointer-coarse:h-11"
				disabled={loading || busy !== null}
				onclick={() => (deleteTarget = null)}
			>
				<X class="size-4" aria-hidden="true" />Cancel
			</Button><Button
				variant="destructive"
				class="pointer-coarse:h-11"
				disabled={loading || busy !== null}
				onclick={remove}
			>
				{#if busy === 'delete'}<Spinner
						class="motion-reduce:animate-none"
						aria-hidden="true"
					/>{:else}<Trash2 class="size-4" aria-hidden="true" />{/if}{busy === 'delete'
					? 'Deleting...'
					: 'Delete backup'}
			</Button>
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

<ResponsiveDialog.Root
	open={clearOpen}
	onOpenChange={(open) => {
		if (!busy) clearOpen = open;
	}}
>
	<ResponsiveDialog.Content title="Clear out old backups" size="sm">
		<ResponsiveDialog.Description>
			Keeps the newest backups, as many as the Backups to keep setting says, and the newest few made
			before an update. Older ones are deleted for good.
		</ResponsiveDialog.Description>
		<div class="mt-4 space-y-3 text-sm" aria-live="polite">
			{#if clearChanged}
				<p class="rounded-lg bg-muted px-3 py-2">
					Which backups would go changed since they were listed, so none were deleted. Check the new
					list.
				</p>
			{/if}
			{#if clearError}
				<Alert.Root variant="destructive">
					<Alert.Description>{clearError}</Alert.Description>
				</Alert.Root>
			{:else if !clearPreview}
				<p class="flex items-center gap-2 text-muted-foreground">
					<Spinner class="size-4 motion-reduce:animate-none" aria-hidden="true" />Checking what
					would go…
				</p>
			{:else if clearPreview.deleted.length === 0}
				<p>Nothing to clear out: every backup is one to keep.</p>
			{:else}
				<p>
					{clearPreview.kept.length}
					{clearPreview.kept.length === 1 ? 'stays' : 'stay'}. {clearPreview.deleted.length === 1
						? 'This one goes'
						: `These ${clearPreview.deleted.length} go`}, freeing {size(clearPreview.freed_bytes)}:
				</p>
				<ul class="max-h-48 divide-y overflow-y-auto rounded-lg border" data-testid="clear-list">
					{#each clearing as backup (backup.id)}
						<li class="flex justify-between gap-3 px-3 py-2">
							<span class="truncate">{backup.label}</span>
							<time
								class="shrink-0 text-muted-foreground"
								datetime={backup.created_at}
								title={formatDateTime(backup.created_at).utc}
							>
								{formatDateTime(backup.created_at).local}
							</time>
						</li>
					{/each}
				</ul>
			{/if}
		</div>
		<ResponsiveDialog.Footer>
			<Button
				variant="outline"
				class="pointer-coarse:h-11"
				disabled={busy !== null}
				onclick={() => (clearOpen = false)}
			>
				<X class="size-4" aria-hidden="true" />Cancel
			</Button>{#if clearPreview && clearPreview.deleted.length > 0}<Button
					variant="destructive"
					class="pointer-coarse:h-11"
					disabled={busy !== null}
					onclick={clearOut}
				>
					{#if busy === 'clear'}<Spinner
							class="motion-reduce:animate-none"
							aria-hidden="true"
						/>{:else}<Trash2 class="size-4" aria-hidden="true" />{/if}{busy === 'clear'
						? 'Deleting...'
						: `Delete ${clearPreview.deleted.length} ${clearPreview.deleted.length === 1 ? 'backup' : 'backups'}`}
				</Button>{/if}
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

<ResponsiveDialog.Root
	open={createOpen}
	onOpenChange={(open) => {
		if (!busy) createOpen = open;
	}}
>
	<ResponsiveDialog.Content title="Create backup">
		<ResponsiveDialog.Description>
			Create a complete backup of this Menagerist. Add an optional label to help recognise it later.
		</ResponsiveDialog.Description>
		<form onsubmit={create} class="mt-4 space-y-4">
			<div class="space-y-2">
				<Label for="backup-label">
					Backup label <span class="font-normal text-muted-foreground">(optional)</span>
				</Label><Input
					id="backup-label"
					bind:value={label}
					maxlength={120}
					class="pointer-coarse:h-11"
					disabled={busy !== null}
				/>
			</div>
			{#if createError}<Alert.Root variant="destructive">
					<Alert.Description>{createError}</Alert.Description>
				</Alert.Root>{/if}
			<ResponsiveDialog.Footer class="mt-0">
				<Button
					variant="outline"
					class="pointer-coarse:h-11"
					disabled={busy !== null}
					onclick={() => (createOpen = false)}
				>
					<X class="size-4" aria-hidden="true" />Cancel
				</Button><Button type="submit" class="pointer-coarse:h-11" disabled={busy !== null}>
					{#if busy === 'create'}<Spinner
							class="motion-reduce:animate-none"
							aria-hidden="true"
						/>{:else}<Plus class="size-4" aria-hidden="true" />{/if}{busy === 'create'
						? 'Creating backup...'
						: 'Create backup'}
				</Button>
			</ResponsiveDialog.Footer>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
