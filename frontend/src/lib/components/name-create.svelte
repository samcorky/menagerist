<script lang="ts">
	import type { NameCreation, CreateOffer } from '$lib/linked-names';
	import * as Popover from '$lib/components/ui/popover/index.js';

	// A name in a field that is none of the person's items: tapping it offers to make one and
	// connect it. Each offer is a type and the way it would be connected. Nothing is made until the
	// person picks, and the page offers an undo.
	let { name, creation }: { name: string; creation: NameCreation } = $props();

	let open = $state(false);
	let creating = $state(false);

	async function create(offer: CreateOffer) {
		if (creating) return;
		creating = true;
		open = false;
		await creation.create(offer);
		creating = false;
	}
</script>

<Popover.Root bind:open>
	<Popover.Trigger>
		{#snippet child({ props })}
			<button
				{...props}
				type="button"
				data-testid="create-from-name"
				aria-label="{name}: make it an item?"
				class="rounded-sm text-left outline-none hover:underline hover:decoration-dotted hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring"
			>
				{name}
			</button>
		{/snippet}
	</Popover.Trigger>
	<Popover.Content align="start" collisionPadding={8} class="w-80 max-w-[calc(100vw-2rem)] gap-2">
		<p class="text-xs text-muted-foreground">You have no item called {name}. Make one?</p>
		<ul class="space-y-1">
			{#each creation.offers as offer (`${offer.type}:${offer.way.key}`)}
				<li>
					<button
						type="button"
						data-testid="create-offer"
						disabled={creating}
						class="w-full rounded-sm px-2 py-1.5 text-left text-sm outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 pointer-coarse:min-h-11"
						onclick={() => create(offer)}
					>
						{offer.typeLabel}
						<span class="text-muted-foreground">· {offer.way.label}</span>
					</button>
				</li>
			{/each}
		</ul>
	</Popover.Content>
</Popover.Root>
