<script lang="ts">
	import type { CollectionResponse } from '$lib/api/client';
	import { MAX_COLLECTION_NAME_LENGTH, validateCollectionName } from '$lib/collections';
	import SaveNamedDialog from '$lib/components/save-named-dialog.svelte';
	import type { Query } from '$lib/query/types';
	import {
		SmartCollectionError,
		describeSaveError,
		saveSmartCollection
	} from '$lib/smart-collections';

	let {
		open = $bindable(false),
		query,
		title = 'Save as smart collection',
		intro = 'Items that match the current conditions are added automatically.',
		connections = false,
		onsaved
	}: {
		open?: boolean;
		/** The search to save. */
		query: Query;
		title?: string;
		intro?: string;
		/** The search is over connections, and the collection lists them. */
		connections?: boolean;
		onsaved: (collection: CollectionResponse) => void;
	} = $props();

	async function save(name: string): Promise<string | null> {
		let collection: CollectionResponse;
		try {
			collection = await saveSmartCollection(name, query, null, connections);
		} catch (e) {
			if (e instanceof SmartCollectionError) return describeSaveError(e, query);
			throw e;
		}
		open = false;
		onsaved(collection);
		return null;
	}
</script>

<SaveNamedDialog
	bind:open
	{title}
	{intro}
	action="Save smart collection"
	maxlength={MAX_COLLECTION_NAME_LENGTH}
	validate={validateCollectionName}
	{save}
/>
