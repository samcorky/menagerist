<script lang="ts">
	import { resolve } from '$app/paths';
	import { nameLinks } from '$lib/linked-names';

	// A name in a field. When it is exactly one of the person's items, it links to that item, with
	// a dotted underline (so a link is told from plain text without a colour) and its type's icon
	// before it; otherwise it is plain text.
	let { name }: { name: string } = $props();

	// The icon is fetched only once a name turns out to be a link, so a page showing plain names
	// never loads the type icons.
	const typeIcon = () => import('./type-icon.svelte');

	const links = nameLinks();
	const found = $derived(links?.(name));
</script>

{#if found}
	<a
		href={resolve('/items/[id]', { id: found.id })}
		data-testid="linked-name"
		class="rounded-sm underline decoration-muted-foreground decoration-dotted underline-offset-4 outline-none hover:decoration-solid focus-visible:ring-2 focus-visible:ring-ring"
	>
		{#if found.look}
			<span aria-hidden="true" class="mr-1 inline-block align-middle">
				{#await typeIcon() then { default: TypeIcon }}
					<TypeIcon icon={found.look.icon} colour={found.look.colour} class="text-xs" />
				{/await}
			</span>
		{/if}{name}{#if found.look}<span class="sr-only"> ({found.look.label})</span>{/if}
	</a>
{:else}
	{name}
{/if}
