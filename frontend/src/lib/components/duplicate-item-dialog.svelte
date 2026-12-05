<script lang="ts">
	import { untrack } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { resolve } from '$app/paths';
	import {
		createEdges,
		duplicateNode,
		listNodes,
		previewDuplicateNode,
		type EdgeTypeResponse,
		type NodeResponse,
		type NodeTypeResponse
	} from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import { choiceText, connectionBody } from '$lib/capture-connection';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { isNamed } from '$lib/connect-create';
	import { parentsByType } from '$lib/connection-limits';
	import {
		DEFAULT_DUPLICATE_CHOICES,
		defaultCopyName,
		duplicateBody,
		linksToOriginal,
		nameForType,
		typeOptions,
		type DuplicateChoices
	} from '$lib/duplicate-item';

	// Copy an item, as it is or as another type. A copy of another type takes what that type has
	// a field for, can be connected back to the original, and may already have a namesake.
	let {
		open,
		node,
		types,
		edgeTypes,
		onOpenChange,
		onDuplicated
	}: {
		open: boolean;
		node: Pick<NodeResponse, 'id' | 'name' | 'type'>;
		types: NodeTypeResponse[];
		edgeTypes: EdgeTypeResponse[];
		onOpenChange: (open: boolean) => void;
		/** `retyped` says the copy was made as another type. */
		onDuplicated: (copy: NodeResponse, retyped: boolean) => void;
	} = $props();

	let name = $state('');
	// The chosen type's slug; empty for no type.
	let type = $state('');
	let choices = $state<DuplicateChoices>({ ...DEFAULT_DUPLICATE_CHOICES });
	let keepRest = $state(false);
	let link = $state('');
	// What the copy would leave behind; null while it is being asked.
	let leftBehind = $state<string[] | null>([]);
	let namesake = $state<NodeResponse | null>(null);
	let saving = $state(false);
	let nameInput = $state<HTMLInputElement | null>(null);

	const changed = $derived(type !== (node.type ?? ''));
	const options = $derived(typeOptions(types));
	const typeLabel = $derived(types.find((t) => t.slug === type)?.label ?? 'item with no type');
	const links = $derived(
		linksToOriginal(edgeTypes, node.type ?? null, type || null, parentsByType(types))
	);
	const chosenLink = $derived(links.find((choice) => choice.key === link));

	// Each opening starts from the defaults, with the name selected for quick overtyping.
	$effect(() => {
		if (!open) return;
		untrack(() => {
			name = defaultCopyName(node.name);
			type = node.type ?? '';
			choices = { ...DEFAULT_DUPLICATE_CHOICES };
			keepRest = false;
			link = '';
			leftBehind = [];
			namesake = null;
		});
		nameInput?.focus();
		nameInput?.select();
	});

	// Only the latest answer may land, so changing the type quickly cannot show an older one.
	let previewId = 0;

	async function chooseType() {
		name = nameForType(name, node.name, changed);
		// A thing of another type seldom belongs on the same shelves.
		choices.collections = !changed;
		keepRest = false;
		link = '';
		const mine = ++previewId;
		if (!changed) {
			leftBehind = [];
			return;
		}
		leftBehind = null;
		const result = await previewDuplicateNode({
			path: { node_id: node.id },
			query: { type: type || undefined }
		});
		if (mine !== previewId) return;
		if (result.error || !result.data) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			leftBehind = [];
			return;
		}
		leftBehind = result.data.left_behind.map((field) => field.label);
	}

	$effect(() => {
		const wanted = name.trim();
		const slug = type;
		namesake = null;
		if (!open || !changed || !slug || !wanted) return;
		let current = true;
		const timer = setTimeout(async () => {
			const result = await listNodes({ query: { type: slug, q: wanted, limit: 50 } });
			if (current) namesake = result.data?.find((item) => isNamed(item, wanted)) ?? null;
		}, 200);
		return () => {
			current = false;
			clearTimeout(timer);
		};
	});

	const extras: { key: keyof DuplicateChoices; label: string; hint: string }[] = $derived([
		{
			key: 'connections',
			label: 'Connections',
			hint: changed
				? 'Links to other items, where the new type allows them'
				: 'Links to other items'
		},
		{ key: 'media', label: 'Photos and files', hint: 'Copied, so each item keeps its own' },
		{ key: 'cover', label: 'Cover image', hint: 'Copied from the original' },
		{ key: 'collections', label: 'Collections', hint: 'Added to the same collections' }
	]);

	async function handleSubmit(event: SubmitEvent) {
		event.preventDefault();
		saving = true;
		const connect = changed ? chosenLink : undefined;
		const retyped = changed;
		const result = await duplicateNode({
			path: { node_id: node.id },
			body: duplicateBody(name, choices, retyped ? { type: type || null, keepRest } : undefined)
		});
		if (result.error || !result.data) {
			saving = false;
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		if (connect) {
			const joined = await createEdges({
				body: connectionBody(connect, node.id, result.data.id)
			});
			if (joined.error) {
				const { description } = networkAwareError(joined);
				toast.error("The copy was made, but couldn't be connected", { description });
			}
		}
		saving = false;
		onOpenChange(false);
		onDuplicated(result.data, retyped);
	}
</script>

<ResponsiveDialog.Root {open} {onOpenChange}>
	<ResponsiveDialog.Content title="Duplicate item" size="md" pinned>
		<form class="flex min-h-0 flex-1 flex-col" onsubmit={handleSubmit}>
			<ResponsiveDialog.Body class="space-y-4 px-1">
				<div class="space-y-1.5">
					<Label for="duplicate-name">Name</Label>
					<Input id="duplicate-name" bind:value={name} bind:ref={nameInput} required />
					<p class="text-sm text-muted-foreground">
						{changed
							? 'The copy takes the description, tags and the details the new type has a field for.'
							: "The copy keeps this item's type, details and tags, and starts with its own history."}
					</p>
				</div>
				<div class="space-y-1.5">
					<Label for="duplicate-type">Item type</Label>
					<NativeSelect.Root
						id="duplicate-type"
						class="w-full"
						bind:value={type}
						onchange={() => void chooseType()}
					>
						<NativeSelect.Option value="">No type</NativeSelect.Option>
						{#each options as option (option.value)}
							<NativeSelect.Option value={option.value}>{option.label}</NativeSelect.Option>
						{/each}
					</NativeSelect.Root>
					<div aria-live="polite" class="space-y-1.5 text-sm empty:hidden">
						{#if namesake}
							<p class="break-words">
								You already have a {typeLabel} called “{namesake.name}”.
								<a
									href={resolve('/items/[id]', { id: namesake.id })}
									class="font-medium underline underline-offset-4"
									onclick={() => onOpenChange(false)}
								>
									Open it
								</a>
							</p>
						{/if}
						{#if changed && leftBehind && leftBehind.length > 0}
							<p class="break-words text-muted-foreground">Left behind: {leftBehind.join(', ')}</p>
							<label class="flex items-center gap-2 pointer-coarse:min-h-11">
								<input
									type="checkbox"
									bind:checked={keepRest}
									class="h-4 w-4 shrink-0 accent-primary"
								/>
								Copy those too
							</label>
						{/if}
					</div>
				</div>
				{#if changed && links.length > 0}
					<div class="space-y-1.5">
						<Label for="duplicate-link">Connect to the original</Label>
						<NativeSelect.Root id="duplicate-link" class="w-full" bind:value={link}>
							<NativeSelect.Option value="">Don't connect</NativeSelect.Option>
							{#each links as choice (choice.key)}
								<NativeSelect.Option value={choice.key}>{choiceText(choice)}</NativeSelect.Option>
							{/each}
						</NativeSelect.Root>
						{#if chosenLink}
							<p class="text-sm break-words text-muted-foreground">
								“{node.name}” {chosenLink.label} the copy.
							</p>
						{/if}
					</div>
				{/if}
				<fieldset class="space-y-2">
					<legend class="text-sm font-medium">Also copy</legend>
					{#each extras as option (option.key)}
						<label class="flex items-start gap-2 text-sm">
							<input
								type="checkbox"
								bind:checked={choices[option.key]}
								class="mt-0.5 h-4 w-4 shrink-0 accent-primary"
							/>
							<span>
								{option.label}
								<span class="block text-muted-foreground">{option.hint}</span>
							</span>
						</label>
					{/each}
				</fieldset>
			</ResponsiveDialog.Body>
			<ResponsiveDialog.Footer>
				<Button type="button" variant="outline" onclick={() => onOpenChange(false)}>Cancel</Button>
				<Button type="submit" disabled={saving || leftBehind === null || name.trim() === ''}>
					{saving ? 'Duplicating…' : 'Duplicate'}
				</Button>
			</ResponsiveDialog.Footer>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
