<script lang="ts">
	import { offerPhotoPlace } from '$lib/photo-place.svelte';
	import Page from '$lib/components/page.svelte';
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { X } from '@lucide/svelte';
	import FileDrop from '$lib/components/file-drop.svelte';
	import { toast } from 'svelte-sonner';
	import {
		attachMedia,
		createNode,
		uploadAndAttachMedia,
		type NodeTypeResponse
	} from '$lib/api/client';
	import { networkAwareError, uploadErrorMessage } from '$lib/api/errors';
	import { captureController, type StagedPhoto } from '$lib/capture.svelte.js';
	import { rowsToAttributes, type AttributeRow } from '$lib/attribute-rows';
	import { fetchAllNodeTypes } from '$lib/node-types';
	import AttributesEditor from '$lib/components/attributes-editor.svelte';
	import type { AttributesSchema } from '$lib/schema-types';
	import { effectiveSchema } from '$lib/node-types';
	import { inheritedFromParent } from '$lib/type-inheritance';
	import BackButton from '$lib/components/back-button.svelte';
	import TypePicker from '$lib/components/type-picker.svelte';
	import TagsInput from '$lib/components/tags-input.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import { Textarea } from '$lib/components/ui/textarea/index.js';
	import { mergeAttributeSchemas } from '$lib/schema-meta';
	import { serverErrorsToFields } from '$lib/validation-messages';
	import { auth } from '$lib/auth.svelte.js';
	import { clearDraft, readDraft, registerDraft } from '$lib/drafts';
	import DraftRestore from '$lib/components/draft-restore.svelte';
	import { untrack } from 'svelte';
	import { textToAsk, type CaptureMatch } from '$lib/capture-matches';
	import { CaptureMatcher } from '$lib/capture-matcher.svelte';
	import AlreadyOwn from '$lib/components/already-own.svelte';
	import IdentifierMatch from '$lib/components/identifier-match.svelte';
	import CaptureMatches from '$lib/components/capture-matches.svelte';

	const DRAFT_KEY = 'item:new';
	type NewItemDraft = {
		name: string;
		description: string;
		selectedType: string | null;
		tags: string[];
		attrRows: AttributeRow[];
		extraSchema: AttributesSchema | null;
		/** A chosen photo cannot be kept, so the prompt asks for it again. */
		hadPhoto: boolean;
	};

	let name = $state('');
	let description = $state('');
	let selectedType = $state<string | null>(null);
	let creatingType = $state(false);
	let tags = $state<string[]>([]);
	let attrRows = $state<AttributeRow[]>([]);
	let extraSchema = $state<AttributesSchema | null>(null);
	let attrServerErrors = $state<Record<string, string> | null>(null);
	let saving = $state(false);
	let photo = $state<File | null>(null);
	let photoPreview = $state<string | null>(null);
	let stagedAsset = $state<StagedPhoto | null>(null);
	let nodeTypes = $state<NodeTypeResponse[]>([]);
	let draft = $state.raw<NewItemDraft | null>(
		auth.user ? readDraft<NewItemDraft>(auth.user.id, DRAFT_KEY) : null
	);

	let nodeSchema = $derived(effectiveSchema(nodeTypes.find((nt) => nt.slug === selectedType)));

	// A typed name is looked up at the sources and the records offered; nothing is filled in
	// until one is picked.
	const matcher = new CaptureMatcher();
	const chosenType = $derived(nodeTypes.find((nt) => nt.slug === selectedType));
	const asking = $derived(textToAsk(null, name));
	$effect(() => {
		const type = chosenType;
		const text = asking;
		if (selectedType !== null && !type) return;
		const search = () => void untrack(() => matcher.search(type, text, false));
		if (!text) {
			search();
			return;
		}
		const timer = setTimeout(search, 800);
		return () => clearTimeout(timer);
	});

	const typeOf = (match: CaptureMatch) => nodeTypes.find((nt) => match.typeIds.includes(nt.id));
	let typedName = '';

	function useMatch(match: CaptureMatch) {
		if (selectedType === null) selectedType = typeOf(match)?.slug ?? null;
		typedName = name;
		name = match.record.title;
	}

	function leaveMatch(match: CaptureMatch) {
		if (name === match.record.title) name = typedName;
	}

	$effect(() => {
		void fetchAllNodeTypes().then((all) => {
			if (all) nodeTypes = all;
		});
		return () => {
			if (photoPreview) URL.revokeObjectURL(photoPreview);
		};
	});

	/** What to keep if the session ends now, or null for an untouched form. */
	function snapshot(): NewItemDraft | null {
		const touched =
			name.trim() !== '' ||
			description.trim() !== '' ||
			selectedType !== null ||
			tags.length > 0 ||
			extraSchema !== null ||
			Object.keys(rowsToAttributes(attrRows, nodeSchema)).length > 0;
		if (!touched) return null;
		return {
			name,
			description,
			selectedType,
			tags,
			attrRows,
			extraSchema,
			hadPhoto: photo !== null || stagedAsset !== null
		};
	}

	$effect(() => registerDraft(DRAFT_KEY, snapshot));

	function forgetDraft() {
		draft = null;
		if (auth.user) clearDraft(auth.user.id, DRAFT_KEY);
	}

	function restoreDraft() {
		if (!draft) return;
		({ name, description, selectedType, tags, attrRows, extraSchema } = draft);
		forgetDraft();
	}

	onMount(() => {
		const pending = captureController.consumePendingHandoff();
		if (pending) {
			name = pending.name;
			selectedType = pending.selectedType;
			if (pending.stagedPhoto) {
				stagedAsset = pending.stagedPhoto;
				photoPreview = pending.stagedPhoto.previewUrl;
			}
			if (pending.details) {
				attrRows = pending.details.rows;
				extraSchema = pending.details.extraSchema;
			}
		}
	});

	function handlePhotoChange(files: FileList | File[]) {
		const file = Array.from(files)[0] ?? null;
		if (photoPreview) URL.revokeObjectURL(photoPreview);
		stagedAsset = null;
		photo = file;
		photoPreview = file ? URL.createObjectURL(file) : null;
	}

	function clearPhoto() {
		if (photoPreview) URL.revokeObjectURL(photoPreview);
		photo = null;
		photoPreview = null;
		stagedAsset = null;
	}

	async function handleSubmit(e: SubmitEvent) {
		e.preventDefault();
		if (!name.trim() || saving || creatingType) return;
		saving = true;
		const result = await createNode({
			body: {
				name: name.trim(),
				type: selectedType || null,
				description: description || null,
				tags,
				attributes: rowsToAttributes(attrRows, mergeAttributeSchemas(nodeSchema, extraSchema)),
				extra_schema: extraSchema
			}
		});
		if (result.error || !result.data) {
			const fieldErrors =
				(
					result.error as {
						errors?: Array<{ path?: string; message?: string; keyword?: string; value?: unknown }>;
					} | null
				)?.errors ?? [];
			const placed = serverErrorsToFields(nodeSchema, fieldErrors);
			if (Object.keys(placed).length) {
				attrServerErrors = placed;
			}
			const { title, description: desc } = networkAwareError(result);
			toast.error(title, { description: desc });
			saving = false;
			return;
		}
		if (stagedAsset) {
			await attachMedia({
				path: { asset_id: stagedAsset.id },
				body: { target_type: 'node', target_id: result.data.id, attribute_key: 'cover' }
			});
			void offerPhotoPlace(result.data.id, stagedAsset.takenAt);
		} else if (photo) {
			const upload = await uploadAndAttachMedia({
				body: {
					file: photo,
					target_type: 'node',
					target_id: result.data.id,
					attribute_key: 'cover'
				}
			});
			if (upload.error) {
				toast.error("Couldn't add the photo", { description: uploadErrorMessage(upload) });
			}
			void offerPhotoPlace(result.data.id, upload.data?.taken_at);
		}
		if (!(await matcher.attach(result.data.id))) {
			toast.error("Saved, but couldn't fill it in from the source");
		}
		forgetDraft();
		await goto(resolve('/items/[id]', { id: result.data.id }));
	}
</script>

<svelte:head>
	<title>New item - Menagerist</title>
</svelte:head>

<Page width="form">
	<BackButton fallback={resolve('/items')} />

	<Card.Root>
		<Card.Header>
			<Card.Title class="font-heading text-xl">New item</Card.Title>
		</Card.Header>
		<Card.Content>
			<form class="space-y-4" onsubmit={handleSubmit}>
				{#if draft}
					<DraftRestore
						notes={draft.hadPhoto ? ['The photo was not kept, so add it again.'] : []}
						onrestore={restoreDraft}
						ondiscard={forgetDraft}
					/>
				{/if}

				<!-- Photo -->
				{#if photoPreview}
					<div class="relative">
						<img
							src={photoPreview}
							alt="Cover preview"
							class="max-h-48 w-full rounded-lg object-cover"
						/>
						<button
							type="button"
							onclick={clearPhoto}
							aria-label="Remove photo"
							class="absolute top-2 right-2 rounded-full bg-black/50 p-1.5 text-white after:absolute after:-inset-2 after:content-[''] hover:bg-black/70"
						>
							<X class="size-3.5" />
						</button>
					</div>
				{:else}
					<FileDrop
						onFiles={handlePhotoChange}
						multiple={false}
						accept="image/*"
						label="Add cover photo"
						camera
					/>
				{/if}

				<!-- Name -->
				<div class="space-y-2">
					<Label for="name">Name</Label>
					<Input id="name" bind:value={name} required autofocus />
				</div>

				<CaptureMatches
					{matcher}
					onuse={useMatch}
					onundo={leaveMatch}
					typeName={selectedType === null ? (match) => typeOf(match)?.label : undefined}
				/>

				<!-- Item type -->
				<div class="space-y-2">
					<Label>Item type</Label>
					<TypePicker bind:value={selectedType} bind:creating={creatingType} />
				</div>
				<AlreadyOwn
					{name}
					type={selectedType}
					typeLabel={chosenType?.label ?? ''}
					types={nodeTypes}
				/>
				<IdentifierMatch
					type={selectedType}
					typeLabel={chosenType?.label ?? ''}
					schema={nodeSchema}
					attributes={rowsToAttributes(attrRows, nodeSchema)}
				/>

				<!-- Description -->
				<div class="space-y-2">
					<Label for="description">Description</Label>
					<Textarea id="description" bind:value={description} />
				</div>

				<TagsInput bind:tags />

				<!-- Attributes (schema-aware when item type selected) -->
				<AttributesEditor
					bind:rows={attrRows}
					bind:extraSchema
					schema={nodeSchema}
					supportsExtraFields={true}
					nodeType={nodeTypes.find((nt) => nt.slug === selectedType)}
					inheritedFrom={inheritedFromParent(
						nodeTypes.find((nt) => nt.slug === selectedType),
						nodeTypes
					)}
					serverErrors={attrServerErrors}
				/>

				<div class="flex justify-end">
					<Button type="submit" disabled={!name.trim() || saving || creatingType}>
						{saving ? 'Saving…' : 'Save'}
					</Button>
				</div>
			</form>
		</Card.Content>
	</Card.Root>
</Page>
