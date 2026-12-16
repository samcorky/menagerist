<script lang="ts">
	import { resolve } from '$app/paths';
	import { formatRelativeTime } from '$lib/format-date';
	import {
		nameChoices,
		nameCreates,
		nameLinks,
		nameSuggestions,
		tellApart,
		type ResolvedName
	} from '$lib/linked-names';
	import NameConnect from '$lib/components/name-connect.svelte';
	import NameCreate from '$lib/components/name-create.svelte';
	import * as Popover from '$lib/components/ui/popover/index.js';

	// A name in a field. When it is exactly one of the person's items, it links to that item, with
	// a dotted underline (so a link is told from plain text without a colour) and its type's icon
	// before it. When it is several, it stays plain with a quiet "Which one?" that lists them to
	// open or connect, never guessing. Where nothing says what type to expect, a match is only
	// suggested, and can be turned down for good. Where it is none of them but an item could be made
	// of it, tapping it offers to. Otherwise it is plain text.
	let { name }: { name: string } = $props();

	// The icon is fetched only once a name turns out to be a link, so a page showing plain names
	// never loads the type icons.
	const typeIcon = () => import('./type-icon.svelte');

	const links = nameLinks();
	const choices = nameChoices();
	const found = $derived(links?.(name));
	const several = $derived(found ? [] : (choices?.(name) ?? []));
	const suggestions = nameSuggestions();
	const suggested = $derived(found || several.length > 1 ? [] : (suggestions?.(name) ?? []));
	const creates = nameCreates();
	const creation = $derived(
		found || several.length > 1 || suggested.length > 0 ? undefined : creates?.(name)
	);
</script>

{#snippet itemLink(item: ResolvedName)}
	<a
		href={resolve('/items/[id]', { id: item.id })}
		data-testid="linked-name"
		class="rounded-sm underline decoration-muted-foreground decoration-dotted underline-offset-4 outline-none hover:decoration-solid focus-visible:ring-2 focus-visible:ring-ring"
	>
		{#if item.look}
			<span aria-hidden="true" class="mr-1 inline-block align-middle">
				{#await typeIcon() then { default: TypeIcon }}
					<TypeIcon icon={item.look.icon} colour={item.look.colour} class="text-xs" />
				{/await}
			</span>
		{/if}{item.name}{#if item.look}<span class="sr-only"> ({item.look.label})</span>{/if}
	</a>
{/snippet}

{#if found}
	{@render itemLink(found)}
	<NameConnect {name} {found} />
{:else if several.length > 1}
	{name}
	<Popover.Root>
		<Popover.Trigger>
			{#snippet child({ props })}
				<button
					{...props}
					type="button"
					data-testid="which-one"
					aria-label="Which {name}? {several.length} of your items have this name"
					class="ml-1 rounded-sm text-xs text-muted-foreground underline underline-offset-4 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
				>
					Which one?
				</button>
			{/snippet}
		</Popover.Trigger>
		<Popover.Content align="start" collisionPadding={8} class="w-80 max-w-[calc(100vw-2rem)] gap-2">
			<p class="text-xs text-muted-foreground">{several.length} of your items are called {name}:</p>
			<ul class="space-y-2">
				{#each several as item (item.id)}
					<li class="space-y-0.5">
						<div class="flex flex-wrap items-center gap-x-1 gap-y-1">
							{@render itemLink(item)}
							<NameConnect name={item.name} found={item} />
						</div>
						<p class="truncate text-xs text-muted-foreground">
							{tellApart(item, item.look?.label, formatRelativeTime)}
						</p>
					</li>
				{/each}
			</ul>
		</Popover.Content>
	</Popover.Root>
{:else if suggested.length > 0}
	{name}
	<Popover.Root>
		<Popover.Trigger>
			{#snippet child({ props })}
				<button
					{...props}
					type="button"
					data-testid="suggested-match"
					aria-label="Suggested match for {name}"
					class="ml-1 rounded-sm text-xs text-muted-foreground underline underline-offset-4 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
				>
					Suggestion
				</button>
			{/snippet}
		</Popover.Trigger>
		<Popover.Content align="start" collisionPadding={8} class="w-80 max-w-[calc(100vw-2rem)] gap-2">
			<p class="text-xs text-muted-foreground">
				{suggested.length === 1 ? 'You have an item' : 'You have items'} called {name}:
			</p>
			<ul class="space-y-2">
				{#each suggested as item (item.id)}
					<li class="space-y-0.5">
						<div class="flex flex-wrap items-center gap-x-1 gap-y-1">
							{@render itemLink(item)}
							<NameConnect name={item.name} found={item} />
						</div>
						<p class="truncate text-xs text-muted-foreground">
							{tellApart(item, item.look?.label, formatRelativeTime)}
						</p>
						<button
							type="button"
							data-testid="dismiss-match"
							class="rounded-sm text-xs text-muted-foreground underline underline-offset-4 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:min-h-11"
							onclick={() => item.dismiss()}
						>
							Don't suggest this again
						</button>
					</li>
				{/each}
			</ul>
		</Popover.Content>
	</Popover.Root>
{:else if creation}
	<NameCreate {name} {creation} />
{:else}
	{name}
{/if}
