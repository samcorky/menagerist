<script lang="ts">
	import { onDestroy } from 'svelte';
	import { Undo2 } from '@lucide/svelte';
	import { resolve } from '$app/paths';
	import { toast } from 'svelte-sonner';
	import {
		getItemImportFile,
		listItemImportFiles,
		undoItemImportFile,
		type ItemImportResponse,
		type KeptEntryResponse
	} from '$lib/api/client';
	import { errorMessage } from '$lib/api/errors';
	import ProgressPanel from '$lib/components/progress-panel.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { waitingText } from '$lib/csv-import';
	import { formatDateTime, formatRelativeTime } from '$lib/format-date';
	import { importLine, isBusy, isUndoing, keptReason, undoQuestion } from '$lib/import-undo';
	import { nextCursor } from '$lib/paging';
	import { resetItemTypeCache } from '$lib/palette-sources';
	import { pollProgress } from '$lib/progress';

	// The person's earlier imports, each with what it did and a way to undo it. Undoing runs on the
	// server; the list is read again until nothing in it is under way. Nothing is drawn until there is
	// an import, and a failed read only hides it.
	const LIMITS = [5, 50, 200];

	let {
		onUndone
	}: { /** An undo ended, which may have removed item types. */ onUndone?: () => void } = $props();

	let size = $state(0);
	let imports = $state<ItemImportResponse[]>([]);
	let more = $state(false);
	let confirming = $state<string | null>(null);
	let working = $state(false);
	let loadingMore = $state(false);
	// Raised when an undo is asked for, so an answer read before that is not shown after it.
	let asked = 0;
	const busy = $derived(imports.some(isBusy));

	interface Listed {
		items: ItemImportResponse[];
		more: boolean;
	}

	async function read(limit: number): Promise<Listed | null> {
		const before = asked;
		const result = await listItemImportFiles({ query: { limit } });
		if (!result.data || before !== asked) return null;
		return {
			items: result.data,
			more: nextCursor(result.response?.headers.get('link')) !== null
		};
	}

	function show(latest: Listed) {
		const ended = imports.some(
			(old) => isUndoing(old) && !latest.items.some((i) => i.id === old.id && isUndoing(i))
		);
		// A file that was uploaded and never imported is not an import.
		imports = latest.items.filter((item) => item.status !== 'uploaded');
		more = latest.more;
		if (ended) {
			resetItemTypeCache();
			onUndone?.();
		}
		// Those files can fill the first page and hide the imports before them.
		if (imports.length === 0 && more && size < LIMITS.length - 1) size += 1;
	}

	$effect(() => {
		const limit = LIMITS[size];
		if (busy) {
			return pollProgress(
				() => read(limit),
				(latest) => {
					if (latest) show(latest);
				}
			);
		}
		let stale = false;
		void read(limit).then((latest) => {
			if (latest && !stale) show(latest);
		});
		return () => {
			stale = true;
		};
	});

	// An undo that ends after the person leaves can take away item types the session has listed.
	onDestroy(() => {
		if (imports.some(isUndoing)) resetItemTypeCache();
	});

	async function showOlder() {
		loadingMore = true;
		const latest = await read(LIMITS[size + 1]);
		loadingMore = false;
		if (!latest) {
			toast.error("Couldn't read the older imports");
			return;
		}
		size += 1;
		show(latest);
	}

	async function undo(item: ItemImportResponse) {
		working = true;
		const result = await undoItemImportFile({ path: { file_id: item.id } });
		// When the answer was lost, or it was undone in another tab, the server knows better.
		const latest =
			result.data ?? (await getItemImportFile({ path: { file_id: item.id } })).data ?? null;
		working = false;
		confirming = null;
		asked += 1;
		if (latest) imports = imports.map((i) => (i.id === latest.id ? latest : i));
		if (!latest || !(isUndoing(latest) || latest.status === 'undone')) {
			toast.error("Couldn't undo the import", { description: errorMessage(result.error) });
		}
	}

	/** Where a kept thing is; one that could not be undone may be in Recently deleted. */
	function address(entry: KeptEntryResponse): string | null {
		if (entry.reason === 'not_allowed') return null;
		if (entry.kind === 'item') return resolve('/items/[id]', { id: entry.id });
		if (entry.kind === 'collection') return resolve('/collections/[id]', { id: entry.id });
		return null;
	}
</script>

{#if imports.length > 0}
	<Card.Root>
		<Card.Header>
			<Card.Title><h2 class="font-heading text-base">Earlier imports</h2></Card.Title>
			<Card.Description>An import can be undone for as long as it is listed here.</Card.Description>
		</Card.Header>
		<Card.Content class="space-y-3">
			<ul class="divide-y" aria-label="Earlier imports">
				{#each imports as item (item.id)}
					{const when = $derived(item.undone_at ?? item.finished_at ?? item.created_at)}
					<li class="space-y-1 py-3 first:pt-0 last:pb-0">
						<p class="text-sm font-medium break-words">{item.filename}</p>
						{#if isUndoing(item)}
							<ProgressPanel
								snapshot={item.status === 'undoing' ? (item.progress ?? null) : null}
								label="Undoing the import"
								fallback={item.status === 'undo_queued' ? waitingText(item.ahead) : 'Starting…'}
							/>
							<p class="text-xs text-muted-foreground">
								You can leave this page; the import is still undone.
							</p>
						{:else}
							<p class="text-xs text-muted-foreground">
								<span role="status">{importLine(item)}</span> ·
								<time datetime={when} title={formatDateTime(when).local}>
									{formatRelativeTime(when)}
								</time>
							</p>
						{/if}
						{#if item.undo_failure}
							<p class="text-xs text-destructive" role="alert">
								It couldn't be undone. {item.undo_failure}
							</p>
						{/if}
						{#if item.undo?.kept.length}
							<section class="space-y-1 pt-1 text-xs" aria-label="Kept">
								<h3 class="font-medium">Kept</h3>
								<ul class="space-y-0.5">
									{#each item.undo.kept as entry, index (index)}
										{const href = $derived(address(entry))}
										<li class="break-words">
											{#if href}
												<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- resolved in `address` -->
												<a class="underline underline-offset-2" {href}>{entry.label}</a>
											{:else}
												{entry.label}
											{/if}
											<span class="text-muted-foreground">· {keptReason(entry)}</span>
										</li>
									{/each}
									{#if item.undo.kept_count > item.undo.kept.length}
										<li class="text-muted-foreground">
											and {(item.undo.kept_count - item.undo.kept.length).toLocaleString('en-GB')} more
										</li>
									{/if}
								</ul>
							</section>
						{/if}
						{#if item.can_undo}
							{#if confirming === item.id}
								<div class="flex flex-wrap items-center gap-2 pt-1 text-xs">
									<span>{undoQuestion(item)}</span>
									<Button
										type="button"
										size="sm"
										class="pointer-coarse:h-11"
										disabled={working}
										onclick={() => void undo(item)}
									>
										{working ? 'Asking…' : 'Undo import'}
									</Button>
									<Button
										type="button"
										variant="ghost"
										size="sm"
										class="pointer-coarse:h-11"
										disabled={working}
										onclick={() => (confirming = null)}
									>
										Cancel
									</Button>
								</div>
							{:else}
								<Button
									type="button"
									variant="ghost"
									size="sm"
									class="-ml-2 h-7 text-xs pointer-coarse:h-11"
									aria-label={`Undo the import of ${item.filename}`}
									onclick={() => (confirming = item.id)}
								>
									<Undo2 class="size-3.5" aria-hidden="true" />
									Undo
								</Button>
							{/if}
						{/if}
					</li>
				{/each}
			</ul>
			{#if more && size < LIMITS.length - 1}
				<Button
					type="button"
					variant="outline"
					size="sm"
					class="pointer-coarse:h-11"
					disabled={loadingMore}
					onclick={() => void showOlder()}
				>
					{loadingMore ? 'Reading…' : 'Show older'}
				</Button>
			{/if}
		</Card.Content>
	</Card.Root>
{/if}
