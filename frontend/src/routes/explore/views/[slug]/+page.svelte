<script lang="ts">
	import { afterNavigate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import type { ViewResponse } from '$lib/api/client';
	import ExploreMap from '$lib/components/explore-map.svelte';
	import Page from '$lib/components/page.svelte';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import ConnectionsPage from '$lib/connections-map/connections-page.svelte';
	import { forgetWhere } from '$lib/field-types/location/ItemsMap.svelte';
	import { forgetLook, readView } from '$lib/saved-views';

	let view = $state.raw<ViewResponse | string | null | undefined>(undefined);
	let attempt = $state(0);

	// Opened afresh it is as it was saved; come back to, it is as it was left.
	let cameBack = false;
	afterNavigate(({ type }) => (cameBack = type === 'popstate'));

	const slug = $derived(page.params.slug ?? '');
	$effect(() => {
		void attempt;
		let stale = false;
		view = undefined;
		void readView(slug).then((found) => {
			if (stale) return;
			if (found && typeof found === 'object' && !cameBack) {
				forgetWhere(`view:${found.id}`);
				forgetLook(found.id);
			}
			view = found;
		});
		return () => {
			stale = true;
		};
	});
</script>

{#if view && typeof view === 'object'}
	{#key view.id}
		{#if view.setup.kind === 'map'}
			<ExploreMap saved={view} />
		{:else}
			<ConnectionsPage saved={view} />
		{/if}
	{/key}
{:else}
	<Page>
		{#if view === undefined}
			<p class="flex items-center gap-2 text-muted-foreground" role="status">
				<Spinner class="size-4" aria-hidden="true" /> Opening the view…
			</p>
		{:else}
			<Alert.Root variant="destructive">
				<Alert.Title>{view ?? 'There is no view here'}</Alert.Title>
				<Alert.Description>
					{#if view === null}
						It may have been deleted, or its link changed.
						<a class="underline" href={resolve('/explore')}>Go to Explore</a>
					{:else}
						<Button
							variant="outline"
							size="sm"
							class="mt-2 pointer-coarse:h-11"
							onclick={() => (attempt += 1)}
						>
							Try again
						</Button>
					{/if}
				</Alert.Description>
			</Alert.Root>
		{/if}
	</Page>
{/if}
