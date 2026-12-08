<script lang="ts">
	import { resolve } from '$app/paths';
	import { nameLinks, type Way } from '$lib/linked-names';
	import { NativeSelect, NativeSelectOption } from '$lib/components/ui/native-select/index.js';

	// A name in a field. When it is exactly one of the person's items, it links to that item, with
	// a dotted underline (so a link is told from plain text without a colour) and its type's icon
	// before it; otherwise it is plain text.
	let { name }: { name: string } = $props();

	// The icon is fetched only once a name turns out to be a link, so a page showing plain names
	// never loads the type icons.
	const typeIcon = () => import('./type-icon.svelte');

	const links = nameLinks();
	const found = $derived(links?.(name));
	let connecting = $state(false);

	// Nothing is connected until the person picks; a way is only ever offered.
	async function connect(way: Way) {
		if (!found || connecting) return;
		connecting = true;
		await found.connect(way);
		connecting = false;
	}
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
	{#if found.ways.length === 1}
		<button
			type="button"
			data-testid="connect-name"
			disabled={connecting}
			aria-label="Connect {name} as {found.ways[0].label}"
			class="ml-1 rounded-sm text-xs text-muted-foreground underline underline-offset-4 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
			onclick={() => connect(found.ways[0])}
		>
			Connect: {found.ways[0].label}
		</button>
	{:else if found.ways.length > 1}
		<NativeSelect
			size="sm"
			data-testid="connect-name"
			class="ml-1 align-middle"
			disabled={connecting}
			aria-label="Connect {name} as"
			value=""
			onchange={(event) => {
				const way = found.ways.find((w) => w.key === event.currentTarget.value);
				event.currentTarget.value = '';
				if (way) void connect(way);
			}}
		>
			<NativeSelectOption value="">Connect as…</NativeSelectOption>
			{#each found.ways as way (way.key)}
				<NativeSelectOption value={way.key}>{way.label}</NativeSelectOption>
			{/each}
		</NativeSelect>
	{/if}
{:else}
	{name}
{/if}
