<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { Library, Pencil, Trash2 } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import { deleteCollection, updateCollection, type CollectionResponse } from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { MAX_COLLECTION_NAME_LENGTH, validateCollectionName } from '$lib/collections';
	import { describeCollectionCount } from '$lib/smart-collections';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import ConfirmDialog from '$lib/components/confirm-dialog.svelte';

	let {
		collection,
		changed,
		saving = false,
		onupdate,
		onrenamed
	}: {
		collection: CollectionResponse;
		/** The filter now differs from the search the collection keeps. */
		changed: boolean;
		saving?: boolean;
		/** Keep the current filter as the collection's search. */
		onupdate: () => void;
		onrenamed: (collection: CollectionResponse) => void;
	} = $props();

	let renameOpen = $state(false);
	let name = $state('');
	let renaming = $state(false);
	let renameError = $state<string | null>(null);
	let deleteOpen = $state(false);
	let deleting = $state(false);
	const nameId = $props.id();

	function openRename() {
		name = collection.name;
		renameError = null;
		renameOpen = true;
	}

	async function rename(event: SubmitEvent) {
		event.preventDefault();
		const problem = validateCollectionName(name);
		if (problem) {
			renameError = problem;
			return;
		}
		renaming = true;
		const result = await updateCollection({
			path: { collection_id: collection.id },
			body: { name: name.trim() }
		});
		renaming = false;
		if (result.error || !result.data) {
			renameError = errorMessage(result.error);
			return;
		}
		renameOpen = false;
		onrenamed(result.data);
	}

	async function remove() {
		deleting = true;
		const result = await deleteCollection({ path: { collection_id: collection.id } });
		deleting = false;
		if (result.error) {
			deleteOpen = false;
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		toast.success('Collection deleted');
		await goto(resolve('/library/connections'));
	}
</script>

<div
	class="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border bg-muted/40 px-4 py-3"
	role="region"
	aria-label="Collection of connections"
>
	<Library class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
	<div class="min-w-48 flex-1">
		<p class="flex flex-wrap items-center gap-x-2 gap-y-1 font-medium">
			<span class="min-w-0 [overflow-wrap:anywhere]">{collection.name}</span>
			<Badge variant="secondary" class="shrink-0">Connections</Badge>
		</p>
		<p class="text-sm text-muted-foreground">{describeCollectionCount(collection)}</p>
	</div>
	{#if changed}
		<Button size="sm" disabled={saving} onclick={onupdate}>
			{saving ? 'Saving…' : 'Save these conditions'}
		</Button>
	{/if}
	<Button size="sm" variant="outline" onclick={openRename}>
		<Pencil />
		Rename
	</Button>
	<Button size="sm" variant="outline" onclick={() => (deleteOpen = true)}>
		<Trash2 />
		Delete
	</Button>
</div>

<ResponsiveDialog.Root open={renameOpen} onOpenChange={(open) => !renaming && (renameOpen = open)}>
	<ResponsiveDialog.Content title="Rename collection" size="md" pinned>
		<form class="flex min-h-0 flex-1 flex-col" onsubmit={rename} novalidate>
			<ResponsiveDialog.Body class="space-y-1.5 px-1">
				<Label for="{nameId}-name">Name</Label>
				<Input
					id="{nameId}-name"
					bind:value={name}
					maxlength={MAX_COLLECTION_NAME_LENGTH}
					autocomplete="off"
					aria-invalid={renameError !== null}
				/>
				{#if renameError}
					<p role="alert" class="text-sm text-destructive">{renameError}</p>
				{/if}
			</ResponsiveDialog.Body>
			<ResponsiveDialog.Footer>
				<Button type="button" variant="outline" onclick={() => (renameOpen = false)}>Cancel</Button>
				<Button type="submit" disabled={renaming}>{renaming ? 'Saving…' : 'Rename'}</Button>
			</ResponsiveDialog.Footer>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

<ConfirmDialog
	open={deleteOpen}
	title="Delete this collection?"
	description="The connections are kept; only the saved search goes."
	busy={deleting}
	busyLabel="Deleting…"
	confirmLabel="Delete"
	onOpenChange={(open) => !deleting && (deleteOpen = open)}
	onConfirm={remove}
/>
