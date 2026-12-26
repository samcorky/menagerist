<script lang="ts">
	import { ListChecks } from '@lucide/svelte';
	import { listTimelineConnections, type TimelineConnectionsRequest } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as DropdownMenu from '$lib/components/ui/dropdown-menu/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import { isShown, toggled, type Shown } from './details';
	import { kindKey, readFrom, type ConnectionKind } from './words';

	// Which connections are said under a timeline's events, from those its items have. They are
	// read when the menu is opened, as most people never open it.
	let {
		whose,
		shown,
		relationships,
		onchange,
		variant = 'outline'
	}: {
		/** Whose dates, as the timeline reads them. */
		whose: TimelineConnectionsRequest;
		shown: Shown;
		relationships: readonly {
			slug: string;
			label: string;
			reverse_label?: string | null;
			directional?: boolean;
		}[];
		onchange: (shown: Shown) => void;
		variant?: 'outline' | 'ghost';
	} = $props();

	let open = $state(false);
	let kinds = $state.raw<ConnectionKind[] | null>(null);
	let failed = $state(false);

	// Read each time it opens: the items, or what they are connected to, may have changed.
	$effect(() => {
		if (!open) return;
		const body = JSON.parse(JSON.stringify(whose)) as TimelineConnectionsRequest;
		let stale = false;
		kinds = null;
		failed = false;
		void listTimelineConnections({ body }).then(
			({ data }) => {
				if (stale) return;
				if (data) {
					kinds = data.connections.map(({ type, outgoing }) => ({
						type,
						outgoing: outgoing ?? true
					}));
				} else failed = true;
			},
			() => {
				if (!stale) failed = true;
			}
		);
		return () => {
			stale = true;
		};
	});

	// How many are ticked, where only those ticked are shown.
	const count = $derived(shown.every ? 0 : shown.kinds.length);
</script>

<DropdownMenu.Root bind:open>
	<DropdownMenu.Trigger>
		{#snippet child({ props })}
			<Button {...props} {variant} size="sm" class="pointer-coarse:h-11">
				<ListChecks aria-hidden="true" />
				Details{count ? ` (${count})` : ''}
			</Button>
		{/snippet}
	</DropdownMenu.Trigger>
	<DropdownMenu.Content align="end" class="max-w-[calc(100vw-1rem)]">
		<DropdownMenu.Label>Connections to show</DropdownMenu.Label>
		{#if failed}
			<p class="px-2 py-1.5 text-sm text-destructive" role="alert">
				Couldn't read these connections.
			</p>
		{:else if kinds === null}
			<p class="flex items-center gap-2 px-2 py-1.5 text-sm text-muted-foreground" role="status">
				<Spinner class="size-4" aria-hidden="true" /> Loading…
			</p>
		{:else if kinds.length === 0}
			<p class="px-2 py-1.5 text-sm text-muted-foreground">
				The items here have no connections to show.
			</p>
		{:else}
			{#each kinds as kind (kindKey(kind))}
				<DropdownMenu.CheckboxItem
					class="pointer-coarse:min-h-11"
					closeOnSelect={false}
					checked={isShown(shown, kind)}
					onCheckedChange={(on) => onchange(toggled(shown, kind, on))}
				>
					{readFrom(kind.type, kind.outgoing, relationships)}
				</DropdownMenu.CheckboxItem>
			{/each}
		{/if}
	</DropdownMenu.Content>
</DropdownMenu.Root>
