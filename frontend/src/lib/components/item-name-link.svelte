<script lang="ts">
	import { resolve } from '$app/paths';
	import { getNode } from '$lib/api/client';

	// An item's name as a link to it, read from the item. A run only keeps ids, so each row of a
	// run's lists asks for its own; only the rows on screen do.
	let {
		itemId,
		name = $bindable(null),
		class: cls = ''
	}: {
		itemId: string;
		/** The name once it is read, for a label that wants it. */
		name?: string | null;
		class?: string;
	} = $props();

	$effect(() => {
		const id = itemId;
		void getNode({ path: { node_id: id } }).then((found) => {
			if (id === itemId) name = found.data?.name ?? 'An item that is no longer there';
		});
	});
</script>

<a
	href={resolve('/items/[id]', { id: itemId })}
	class="font-medium break-words underline-offset-4 hover:underline {cls}"
>
	{name ?? 'Loading…'}
</a>
