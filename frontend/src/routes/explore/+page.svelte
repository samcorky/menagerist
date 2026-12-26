<script lang="ts">
	import { resolve } from '$app/paths';
	import Page from '$lib/components/page.svelte';
	import SavedViewsList from '$lib/components/saved-views-list.svelte';
	import * as Item from '$lib/components/ui/item/index.js';
	import { CalendarDays, ChevronRight, MapPinned, Waypoints } from '@lucide/svelte';
</script>

<svelte:head>
	<title>Explore - Menagerist</title>
</svelte:head>

<Page>
	<div>
		<h1 class="font-heading text-3xl font-semibold tracking-tight">Explore</h1>
		<p class="mt-1 text-muted-foreground">Look at your collection from other angles.</p>
	</div>

	<Item.Group>
		<Item.Root variant="outline">
			{#snippet child({ props })}
				<a href={resolve('/explore/map')} {...props}>
					<Item.Media variant="icon"><MapPinned aria-hidden="true" /></Item.Media>
					<Item.Content>
						<Item.Title>Map</Item.Title>
						<Item.Description>See where your items are.</Item.Description>
					</Item.Content>
					<Item.Actions><ChevronRight class="size-4" aria-hidden="true" /></Item.Actions>
				</a>
			{/snippet}
		</Item.Root>
		<Item.Root variant="outline">
			{#snippet child({ props })}
				<a href={resolve('/explore/connections')} {...props}>
					<Item.Media variant="icon"><Waypoints aria-hidden="true" /></Item.Media>
					<Item.Content>
						<Item.Title>Connections map</Item.Title>
						<Item.Description>See how your items connect to each other.</Item.Description>
					</Item.Content>
					<Item.Actions><ChevronRight class="size-4" aria-hidden="true" /></Item.Actions>
				</a>
			{/snippet}
		</Item.Root>
		<Item.Root variant="outline">
			{#snippet child({ props })}
				<a href={resolve('/explore/timeline')} {...props}>
					<Item.Media variant="icon"><CalendarDays aria-hidden="true" /></Item.Media>
					<Item.Content>
						<Item.Title>Timeline</Item.Title>
						<Item.Description>See when things happened, in order.</Item.Description>
					</Item.Content>
					<Item.Actions><ChevronRight class="size-4" aria-hidden="true" /></Item.Actions>
				</a>
			{/snippet}
		</Item.Root>
	</Item.Group>

	<SavedViewsList />
</Page>
