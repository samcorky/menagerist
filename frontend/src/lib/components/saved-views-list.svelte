<script lang="ts">
	import { onMount } from 'svelte';
	import { resolve } from '$app/paths';
	import { MapPinned, Waypoints } from '@lucide/svelte';
	import { listViews, type ViewResponse } from '$lib/api/client';
	import { auth } from '$lib/auth.svelte.js';
	import ListFoot from '$lib/components/list-foot.svelte';
	import ViewMenu from '$lib/components/view-menu.svelte';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Item from '$lib/components/ui/item/index.js';
	import { PagedList } from '$lib/paged-list.svelte';
	import { viewKindLabel, viewPath } from '$lib/saved-views';

	const list = new PagedList<ViewResponse, null>(({ after }) =>
		listViews({ query: { after, limit: 50, sort: ['name'] } })
	);
	const reload = () => void list.load(null, { keepRows: true });
	// In place: a list read again would take the dialog it was changed in away with the row.
	const replace = (changed: ViewResponse) =>
		(list.rows = list.rows.map((row) => (row.id === changed.id ? changed : row)));
	onMount(reload);

	const canChange = $derived(auth.can('views:view:write'));
	let heading = $state<HTMLHeadingElement>();
</script>

<section class="flex flex-col gap-3" aria-labelledby="saved-views">
	<h2
		bind:this={heading}
		id="saved-views"
		tabindex="-1"
		class="font-heading text-xl font-semibold outline-none"
	>
		Saved views
	</h2>
	{#if list.failed}
		<Alert.Root variant="destructive">
			<Alert.Title>Couldn't load your saved views</Alert.Title>
			<Alert.Description>
				<Button variant="outline" size="sm" class="mt-2 pointer-coarse:h-11" onclick={reload}>
					Try again
				</Button>
			</Alert.Description>
		</Alert.Root>
	{:else if list.rows.length > 0}
		<Item.Group>
			{#each list.rows as view (view.id)}
				<!-- The link covers the row; the menu sits on top of it. -->
				<Item.Root variant="outline" class="relative">
					<Item.Media variant="icon">
						{#if view.setup.kind === 'map'}
							<MapPinned aria-hidden="true" />
						{:else}
							<Waypoints aria-hidden="true" />
						{/if}
					</Item.Media>
					<Item.Content class="min-w-0">
						<Item.Title class="max-w-full">
							<a
								href={resolve(viewPath(view.slug))}
								class="truncate after:absolute after:inset-0 after:rounded-[inherit] focus-visible:outline-none focus-visible:after:ring-3 focus-visible:after:ring-ring/30"
							>
								{view.name}
							</a>
						</Item.Title>
						<Item.Description>{viewKindLabel(view.setup.kind)}</Item.Description>
					</Item.Content>
					{#if canChange}
						<Item.Actions class="relative z-10">
							<ViewMenu
								{view}
								listed
								onchanged={replace}
								ondeleted={() => {
									reload();
									heading?.focus();
								}}
								onrestored={reload}
							/>
						</Item.Actions>
					{/if}
				</Item.Root>
			{/each}
		</Item.Group>
		<ListFoot
			loading={list.loading}
			hasMore={list.hasMore}
			failed={list.nextFailed}
			rows={list.rows.length}
			noun="saved view"
			total={list.total}
			onload={() => void list.loadMore()}
			onretry={() => void list.retry()}
		/>
	{:else if !list.loading}
		<p class="text-muted-foreground">
			Set up a map or connections map, then choose Save view to keep it here.
		</p>
	{/if}
</section>
