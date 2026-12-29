<script lang="ts">
	import { photoPlaces } from '$lib/photo-place.svelte';
	import { memory } from '$lib/memory.svelte';
	import { DISMISSED_MATCHES } from '$lib/linked-names';
	import Page from '$lib/components/page.svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { Copy, Download, Pencil, Plus, Star, Trash2, Waypoints, X } from '@lucide/svelte';
	import ShareIcon from '$lib/components/share-icon.svelte';
	import type { ExportRequest } from '$lib/preset-packs';
	import ExportFlow from '$lib/components/export-flow.svelte';
	import {
		createEdge,
		createEdges,
		restoreEdge,
		createNode,
		deleteEdge,
		deleteNode,
		getEdge,
		getNode,
		listEdges,
		listEdgeTypes,
		listItemSources,
		listNodes,
		updateNode,
		type EdgeResponse,
		type EdgeTypeResponse,
		type ItemSourceResponse,
		type NodeResponse,
		type NodeTypeResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { toast } from 'svelte-sonner';
	import { attributesToRows, rowsToAttributes, type AttributeRow } from '$lib/attribute-rows';
	import AttributesEditor from '$lib/components/attributes-editor.svelte';
	import FieldProgress from '$lib/components/field-progress.svelte';
	import { fieldProgress } from '$lib/field-progress';
	import EditConnectionDialog from '$lib/components/edit-connection-dialog.svelte';
	import type { AttributesSchema, JsonSchemaProperty } from '$lib/schema-types';
	import { effectiveSchema, fetchAllNodeTypes } from '$lib/node-types';
	import { fetchItemsById } from '$lib/fetch-items';
	import { mergeAttributeSchemas, readPropMeta, readSchemaMeta } from '$lib/schema-meta';
	import { normalise, isSectionItem } from '$lib/layout';
	import { coreForProp } from '$lib/field-types';
	import { formatDateTime, formatRelativeTime } from '$lib/format-date';
	import { loadExampleIds } from '$lib/examples';
	import { coarsePointer } from '$lib/viewport.svelte';
	import { absoluteUrl, shareLinkWithFeedback } from '$lib/share';
	import BackButton from '$lib/components/back-button.svelte';
	import ConfirmDialog from '$lib/components/confirm-dialog.svelte';
	import DuplicateItemDialog from '$lib/components/duplicate-item-dialog.svelte';
	import TagList from '$lib/components/tag-list.svelte';
	import TagsInput from '$lib/components/tags-input.svelte';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { tick, untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { offlineController } from '$lib/offline.svelte.js';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import NotFound from '$lib/components/not-found.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Toggle } from '$lib/components/ui/toggle/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import { Separator } from '$lib/components/ui/separator/index.js';
	import ItemDetailSkeleton from '$lib/components/item-detail-skeleton.svelte';
	import { Textarea } from '$lib/components/ui/textarea/index.js';
	import * as Tooltip from '$lib/components/ui/popover-tooltip/index.js';
	import { serverErrorsToFields } from '$lib/validation-messages';
	import TypePicker from '$lib/components/type-picker.svelte';
	import { retypeImpact } from '$lib/retype';
	import ItemCollections from '$lib/components/item-collections.svelte';
	import ItemTimeline from '$lib/timeline/item-timeline.svelte';
	import ItemContents from '$lib/components/item-contents.svelte';
	import ItemSources from '$lib/components/item-sources.svelte';
	import ItemPath from '$lib/components/item-path.svelte';
	import { reachChoices } from '$lib/item-reach';
	import { allowsItemType, fitsLimits, parentsByType } from '$lib/connection-limits';
	import {
		choiceNamed,
		connectionChoices,
		matchingChoices,
		reverseName,
		type ConnectionChoice,
		choiceText
	} from '$lib/capture-connection';
	import ItemHistory from '$lib/components/item-history.svelte';
	import ConnectCreateRows from '$lib/components/connect-create-rows.svelte';
	import NewItemSources from '$lib/components/new-item-sources.svelte';
	import { createOffer, isNamed, type CreateChoice } from '$lib/connect-create';
	import ItemTypeBadge from '$lib/components/item-type-badge.svelte';
	import ConnectionCard from '$lib/components/connection-card.svelte';
	import { familySections, groupConnections } from '$lib/connection-groups';
	import { asApplied } from '$lib/edge-types';
	import { connectedTo } from '$lib/record-connect';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import { typeLook as itemTypeLook } from '$lib/item-type-look';
	import {
		linkNames,
		severalNamed,
		namesIn,
		endsOf,
		itemsNaming,
		provideNameChoices,
		provideNameCreates,
		createOffers,
		readsAsName,
		provideNameLinks,
		provideNameSuggestions,
		suggestedNames,
		dismissalKey,
		typesToLookIn,
		waysToConnect,
		type CreateOffer,
		type LinkedItem,
		type ResolvedName,
		type Way
	} from '$lib/linked-names';
	import { foldText } from '$lib/fold-text';
	import LinkedName from '$lib/components/linked-name.svelte';
	import {
		appearanceOf,
		connectionsComeFirst,
		inheritedFromParent,
		showsSourcePicture,
		showsSourcesPanel
	} from '$lib/type-inheritance';
	import SourcesPanel from '$lib/components/sources-panel.svelte';
	import { preferences } from '$lib/preferences.svelte';
	import CoverPlaceholder from '$lib/components/cover-placeholder.svelte';
	import MediaGallery from '$lib/components/media-gallery.svelte';
	import SaveLinkCopy from '$lib/components/save-link-copy.svelte';
	import { looksLikeFile } from '$lib/linked-file';
	import { mediaSetsOf } from '$lib/media-sets';
	import SourceCover from '$lib/components/source-cover.svelte';
	import NodeCover from '$lib/components/node-cover.svelte';
	import { itemPreviewFor } from '$lib/item-preview';
	import NodeSummary from '$lib/components/node-summary.svelte';
	import { registerShortcut } from '$lib/shortcuts.svelte';
	import { auth } from '$lib/auth.svelte.js';
	import { clearDraft, readDraft, registerDraft } from '$lib/drafts';
	import DraftRestore from '$lib/components/draft-restore.svelte';

	type ItemEditDraft = {
		name: string;
		description: string;
		tags: string[];
		attributeRows: AttributeRow[];
		extraSchema: AttributesSchema | null;
		/** The item's `updated_at` when the edit began, to tell whether it changed since. */
		base: string;
	};

	let nodeId = $derived(page.params.id!);
	// Bumped when a cover is added from the placeholder, so the cover and the Files card reload.
	let coverVersion = $state(0);
	// The gallery changed the cover: the one above reads again, and the gallery stays as it is.
	let headerCoverVersion = $state(0);

	let node = $state<NodeResponse | null>(null);
	let edges = $state<EdgeResponse[]>([]);
	let otherNodes = $state<NodeResponse[]>([]);
	let edgeTypes = $state<EdgeTypeResponse[]>([]);
	let nodeTypes = $state<NodeTypeResponse[]>([]);
	const typeOfNode = $derived(nodeTypes.find((nt) => nt.slug === node?.type));
	// A subtype is drawn with its parent's icon and colour until it sets its own.
	const typeLook = $derived(appearanceOf(node?.type, nodeTypes));
	// A connection type's limit on a parent type covers its subtypes.
	const parentOfType = $derived(parentsByType(nodeTypes));
	let settingType = $state(false);
	// A type change waiting for a yes, because some values would have no field to show them.
	let pendingType = $state<{ slug: string | null; orphaned: string[] } | null>(null);
	// Remounts the picker so it shows the saved type again after a cancelled or refused change.
	let typePickerKey = $state(0);
	let nodesById = $derived(new Map(otherNodes.map((candidate) => [candidate.id, candidate])));
	let edgeTypesById = $derived(new Map(edgeTypes.map((et) => [et.slug, et])));
	// Connections grouped by relationship, as cards; a big group shows its first few until asked.
	const GROUP_PREVIEW = 8;
	const connectionGroups = $derived(groupConnections(edges, nodeId, edgeTypes));
	const connectionSections = $derived(familySections(connectionGroups, edgeTypes));
	const expandedGroups = new SvelteSet<string>();
	function toggleGroup(key: string) {
		if (expandedGroups.has(key)) expandedGroups.delete(key);
		else expandedGroups.add(key);
	}
	// Where this item sits and what it holds, along relationships that have a direction.
	let reach = $derived(reachChoices(nodeId, edges, edgeTypes));
	// Changes when a connection is added or removed, so the trail and contents fetch again.
	let reachKey = $derived(edges.map((e) => e.id).join());
	// Counts up once the server has removed one: it leaves `edges` before that.
	let edgesRemoved = $state(0);
	// A date may be on the item or on any of its connections.
	const timelineKey = $derived(
		[edgesRemoved, node?.updated_at, ...edges.map((e) => `${e.id}@${e.updated_at}`)].join()
	);
	let nodeSchema = $derived(effectiveSchema(nodeTypes.find((nt) => nt.slug === node?.type)));
	// An item the connections say most about shows them before its fields (#1079).
	const connectionsFirst = $derived(connectionsComeFirst(node?.type, nodeTypes));
	// From your sources shows unless the item's type or the person has turned it off (#1786). It
	// waits for the item's type, which is read after the item, so a type that turns it off is never
	// overtaken by the default.
	const sourcesPanel = $derived(
		(node?.type == null || nodeTypes.some((type) => type.slug === node?.type)) &&
			showsSourcesPanel(node?.type, nodeTypes) &&
			preferences.value('enrichment.sources_panel') !== false
	);
	let schemaLayout = $derived(
		nodeSchema ? normalise(readSchemaMeta(nodeSchema).layout, nodeSchema.properties) : []
	);
	let now = $state(new Date());
	$effect(() => {
		const id = setInterval(() => (now = new Date()), 60_000);
		return () => clearInterval(id);
	});

	let createdAt = $derived(
		node
			? {
					relative: formatRelativeTime(node.created_at, now),
					utc: formatDateTime(node.created_at).utc
				}
			: null
	);
	let updatedAt = $derived(
		node
			? {
					relative: formatRelativeTime(node.updated_at, now),
					utc: formatDateTime(node.updated_at).utc
				}
			: null
	);
	let wasEdited = $derived(node ? node.updated_at !== node.created_at : false);
	let loading = $state(true);
	let notFound = $state(false);
	let loadFailed = $state(false);
	let mode = $state<'read' | 'edit'>('read');
	let editFormEl = $state<HTMLFormElement | null>(null);
	let nameInputEl = $state<HTMLInputElement | null>(null);

	let name = $state('');
	let description = $state('');
	let tags = $state<string[]>([]);
	let attributeRows = $state<AttributeRow[]>([]);
	// What the item's type works out for it, by field key (see `NodeResponse.computed`).
	let computedByKey = $derived(new Map((node?.computed ?? []).map((c) => [c.key, c])));
	// Another field of this item, stored or worked out, for a progress field to read.
	function fieldValueOf(key: string): unknown {
		const worked = computedByKey.get(key);
		return worked ? worked.value : attributeRows.find((row) => row.key === key)?.value;
	}
	let extraSchema = $state<AttributesSchema | null>(null);

	// Names in this item's text and list fields that are exactly one of the person's items of a
	// type the item's connection types join it to. They show as links; nothing is written.
	const namesInFields = $derived.by(() => {
		const names: string[] = [];
		for (const schema of [nodeSchema, extraSchema]) {
			for (const [key, prop] of Object.entries(schema?.properties ?? {})) {
				const value = attributeRows.find((row) => row.key === key)?.value;
				names.push(...namesIn(coreForProp(prop)?.kind, value));
			}
		}
		return [...new Set(names)].slice(0, 30);
	});
	const typesToLink = $derived(typesToLookIn(node?.type ?? null, edgeTypes, parentOfType));
	let linkedNames = $state.raw(new Map<string, LinkedItem>());
	// Names that are several of the person's items: listed to choose from, never guessed.
	let severalNames = $state.raw(new Map<string, LinkedItem[]>());
	// Names with a match nothing expects: suggested, never linked, until turned down.
	let possibleNames = $state.raw({ names: [] as string[], candidates: [] as LinkedItem[] });
	const dismissedMatches = $derived(
		new Set(memory.entries(DISMISSED_MATCHES).map((entry) => entry.key))
	);
	const suggested = $derived(
		suggestedNames(
			possibleNames.names,
			possibleNames.candidates,
			new Set([...linkedNames.keys(), ...severalNames.keys()]),
			nodeId,
			dismissedMatches
		)
	);
	function dismissMatch(otherId: string) {
		memory.remember(DISMISSED_MATCHES, dismissalKey(nodeId, otherId));
	}
	provideNameSuggestions((name) =>
		(suggested.get(foldText(name)) ?? [])
			.filter((item) => !edges.some((e) => e.source_id === item.id || e.target_id === item.id))
			.map((item) => ({ ...offered(item), dismiss: () => dismissMatch(item.id) }))
	);
	$effect(() => {
		const names = namesInFields;
		const lookIn = typesToLink;
		const self = nodeId;
		const parents = parentOfType;
		if (names.length === 0) {
			linkedNames = new Map();
			severalNames = new Map();
			possibleNames = { names: [], candidates: [] };
			return;
		}
		let current = true;
		// Held back a moment, so typing in a field does not look up every keystroke.
		const timer = setTimeout(async () => {
			const answers = await Promise.all(names.map((q) => listNodes({ query: { q, limit: 50 } })));
			if (!current) return;
			const candidates = answers.flatMap((a) => a.data ?? []);
			linkedNames = linkNames(names, candidates, lookIn, self, parents);
			severalNames = severalNamed(names, candidates, lookIn, self, parents);
			possibleNames = { names, candidates };
		}, 300);
		return () => {
			current = false;
			clearTimeout(timer);
		};
	});
	// What each name that is one of the person's items offers: how it could be connected, which is
	// nothing once it is.
	function offered(item: LinkedItem): ResolvedName {
		const connected = edges.some((e) => e.source_id === item.id || e.target_id === item.id);
		return {
			...item,
			look: itemTypeLook(item.type, nodeTypes),
			ways: waysToConnect(edgeChoices, item.type, connected, parentOfType),
			connect: (way) => connectName(item, way)
		};
	}
	provideNameLinks((name) => {
		const item = linkedNames.get(foldText(name));
		return item ? offered(item) : undefined;
	});
	provideNameChoices((name) => (severalNames.get(foldText(name)) ?? []).map(offered));
	// A name that is none of the person's items can be made into one, of a type and connection the
	// connection types allow. Nothing is made until the person picks, and it can be undone.
	provideNameCreates((name) => {
		const offers = createOffers(edgeChoices, nodeTypes);
		return offers.length > 0 && readsAsName(name) && !offlineController.offline
			? { offers, create: (offer) => createFromName(name, offer) }
			: undefined;
	});
	async function createFromName(name: string, offer: CreateOffer) {
		const made = await createNode({ body: { name: name.trim(), type: offer.type } });
		if (made.error || !made.data) {
			const { title, description: desc } = networkAwareError(made);
			toast.error(title, { description: desc });
			return;
		}
		const item = made.data;
		const ends = endsOf(offer.way, nodeId, item.id);
		const result = await createEdge({
			body: { ...ends, type: offer.way.typeSlug, attributes: {} }
		});
		if (result.error || !result.data) {
			await deleteNode({ path: { node_id: item.id } });
			const { title, description: desc } = networkAwareError(result);
			toast.error(title, { description: desc });
			return;
		}
		const edge = result.data;
		edges = [...edges, edge];
		otherNodes = [...otherNodes, item];
		linkedNames = new Map([...linkedNames, [foldText(name), item]]);
		toast(`Made ${item.name} and connected it`, {
			action: {
				label: 'Undo',
				onClick: async () => {
					await handleDeleteEdge(edge);
					await deleteNode({ path: { node_id: item.id } });
					otherNodes = otherNodes.filter((n) => n.id !== item.id);
					linkedNames = new Map([...linkedNames].filter(([key]) => key !== foldText(name)));
				}
			},
			duration: 5000
		});
	}
	// The named items not yet connected, once each however many fields name them.
	const unconnectedNames = $derived(
		[...new Map([...linkedNames.values()].map((item) => [item.id, item])).values()]
			.map(offered)
			.filter((entry) => entry.ways.length > 0)
	);
	// Those with one way to connect can be connected together; one with a choice stays by its field.
	const connectableTogether = $derived(unconnectedNames.filter((entry) => entry.ways.length === 1));
	// Items of the person's whose fields name this one, found by its name.
	let namingThis = $state.raw<LinkedItem[]>([]);
	$effect(() => {
		const name = node?.name ?? '';
		const lookIn = typesToLink;
		const self = nodeId;
		const parents = parentOfType;
		if (!name.trim() || lookIn.length === 0) {
			namingThis = [];
			return;
		}
		let current = true;
		const timer = setTimeout(async () => {
			const answer = await listNodes({ query: { q: name, limit: 50 } });
			if (!current) return;
			namingThis = itemsNaming(name, answer.data ?? [], lookIn, self, parents);
		}, 300);
		return () => {
			current = false;
			clearTimeout(timer);
		};
	});
	// Each of them not yet connected here, with the ways it could be, read from its own end.
	const namingOffers = $derived(
		namingThis
			.map((item) => {
				const connected = edges.some((e) => e.source_id === item.id || e.target_id === item.id);
				const choices = connectionChoices(edgeTypes, item.type ?? null, parentOfType);
				return { item, ways: waysToConnect(choices, node?.type, connected, parentOfType) };
			})
			.filter((offer) => offer.ways.length > 0)
	);
	const namingTogether = $derived(namingOffers.filter((offer) => offer.ways.length === 1));
	let connectingNaming = $state(false);
	async function connectNaming() {
		connectingNaming = true;
		for (const offer of namingTogether) await connectName(offer.item, offer.ways[0], true);
		connectingNaming = false;
	}
	let connectingAll = $state(false);
	async function connectAll() {
		connectingAll = true;
		for (const entry of connectableTogether) await entry.connect(entry.ways[0]);
		connectingAll = false;
	}

	// Connect this item to the item a name in one of its fields names, the way the person picked.
	// `naming` is an item whose own field names this one, so it sits at the end the way says.
	async function connectName(item: LinkedItem, way: Way, naming = false) {
		const ends = naming ? endsOf(way, item.id, nodeId) : endsOf(way, nodeId, item.id);
		const result = await createEdge({ body: { ...ends, type: way.typeSlug, attributes: {} } });
		if (result.error || !result.data) {
			const { title, description: desc } = networkAwareError(result);
			toast.error(title, { description: desc });
			return;
		}
		const made = result.data;
		edges = [...edges, made];
		if (!otherNodes.some((n) => n.id === item.id)) {
			otherNodes = [...otherNodes, item as NodeResponse];
		}
		toast(`Connected to ${item.name}`, {
			action: { label: 'Undo', onClick: () => void handleDeleteEdge(made) },
			duration: 5000
		});
	}
	let extraLayout = $derived(
		extraSchema ? normalise(readSchemaMeta(extraSchema).layout, extraSchema.properties) : []
	);
	let attributeServerErrors = $state<Record<string, string> | null>(null);
	let saving = $state(false);
	let draft = $state.raw<ItemEditDraft | null>(null);
	let draftKey = $derived(`item:${nodeId}`);
	let deletingNode = $state(false);
	let confirmDeleteNode = $state(false);
	let duplicateOpen = $state(false);
	let exporting = $state(false);
	let exportRequest = $state.raw<ExportRequest | null>(null);

	/** Save this item, with its type and the lists the type uses, as a file to import again. */
	function handleExport() {
		if (!node || exporting) return;
		exportRequest = { body: { item_ids: [node.id] }, name: node.name };
	}

	let editingEdge = $state<EdgeResponse | null>(null);
	let edgeSchema = $derived(editingEdge ? edgeTypeSchemaOf(editingEdge) : null);
	let editingOther = $derived(editingEdge ? nodesById.get(otherNodeId(editingEdge)) : undefined);
	// What the connection is, as this item reads it: "Written by Matilda".
	const editHeading = $derived.by(() => {
		if (!editingEdge) return '';
		const type = edgeTypesById.get(editingEdge.type);
		const reading = type
			? editingEdge.source_id === nodeId
				? type.label
				: (type.reverse_label ?? type.label)
			: editingEdge.type;
		return `${reading} ${editingOther?.name ?? ''}`.trim();
	});
	let editTrigger = $state.raw<HTMLElement | null>(null);

	let newEdgeType = $state('');
	// Read from the other end: the picked items are where the connections start.
	let newEdgeReverse = $state(false);
	let selectedTargets = $state<NodeResponse[]>([]);
	let newEdgeRows = $state<AttributeRow[]>([]);
	let creatingEdge = $state(false);
	let edgeTargetSearch = $state('');
	let edgeTargetOpen = $state(false);
	// What is typed in the relationship box.
	let edgeTypeSearch = $state('');
	// Each relationship read either way, as far as this item's type fits that end.
	let edgeChoices = $derived(connectionChoices(edgeTypes, node?.type ?? null, parentOfType));
	let listedChoices = $derived(
		matchingChoices(
			edgeChoices,
			edgeTypeSearch,
			selectedTargets.map((t) => t.type),
			parentOfType
		)
	);
	let chosenReading = $derived(
		edgeChoices.find((c) => c.typeSlug === newEdgeType && c.reverse === newEdgeReverse)
	);
	// A connection type with its own fields can join the same two items again, each time with its
	// own details; one without would only repeat itself, so the server skips it.
	let chosenHasFields = $derived(
		Object.keys(
			(edgeTypesById.get(newEdgeType)?.attributes_schema as AttributesSchema | null)?.properties ??
				{}
		).length > 0
	);
	let alreadyJoined = $derived.by(() => {
		if (!chosenHasFields) return [];
		const ids = connectedTo(
			edges.filter((e) => e.type === newEdgeType),
			nodeId
		);
		return selectedTargets.filter((target) => ids.has(target.id));
	});

	// The item types allowed at the end the picked items take.
	let otherEndTypes = $derived(
		chosenReading?.pickedTypes ?? edgeTypesById.get(newEdgeType)?.target_types ?? []
	);

	// Once a connection type is chosen, only items its target end allows are offered.
	// The server matches the text over every item (name, description and field values, ignoring
	// case and accents), not only the first few hundred this page loaded for naming connections.
	let targetMatches = $state<NodeResponse[]>([]);
	// The matches for the name that would be created, which is this item's while nothing is typed.
	let nameMatches = $state<NodeResponse[]>([]);
	// The search text the matches answer; null until the first answer.
	let matchedText = $state<string | null>(null);
	let targetSeq = 0;
	$effect(() => {
		if (!edgeTargetOpen) return;
		const text = edgeTargetSearch.trim();
		const own = text ? '' : (node?.name.trim() ?? '');
		const timer = setTimeout(async () => {
			const mine = ++targetSeq;
			const [result, named] = await Promise.all([
				listNodes({ query: { limit: 50, q: text || undefined } }),
				own ? listNodes({ query: { limit: 100, q: own } }) : null
			]);
			if (mine !== targetSeq || result.error || !result.data) return;
			targetMatches = result.data;
			nameMatches = named ? (named.data ?? []) : result.data;
			matchedText = text;
		}, 200);
		return () => clearTimeout(timer);
	});
	function canPick(candidate: NodeResponse): boolean {
		return (
			candidate.id !== nodeId &&
			!selectedTargets.some((t) => t.id === candidate.id) &&
			allowsItemType(otherEndTypes, candidate.type, parentOfType)
		);
	}

	// Creating is offered only once the matches for this text are in, so it is never picked for an
	// item that exists but has not been listed yet.
	let creatingTarget = $state(false);
	let targetOffer = $derived(
		matchedText === edgeTargetSearch.trim()
			? createOffer(
					edgeTypesById.has(newEdgeType) ? { target_types: [...otherEndTypes] } : undefined,
					nodeTypes,
					edgeTargetSearch,
					node?.name ?? '',
					selectedTargets.map((target) => target.name)
				)
			: null
	);
	// Items already called what would be created are listed beside the offer.
	let namesakes = $derived.by(() => {
		const offered = targetOffer?.name;
		return offered ? nameMatches.filter((n) => canPick(n) && isNamed(n, offered)) : [];
	});
	let filteredNodes = $derived(
		targetMatches.filter((n) => canPick(n) && !namesakes.some((same) => same.id === n.id))
	);

	// A new item whose type has sources is looked for at them.
	let newItem = $state.raw<{
		item: NodeResponse;
		sources: ItemSourceResponse[];
		note: string;
	} | null>(null);
	// Bumped when a source of this item was linked elsewhere on the page, so its card reads again.
	let sourcesVersion = $state(0);

	// Creates the item with the offered name and picks it, without leaving the page.
	async function createTarget(choice: CreateChoice) {
		if (!targetOffer || creatingTarget) return;
		creatingTarget = true;
		const result = await createNode({ body: { name: targetOffer.name, type: choice.type } });
		if (result.error || !result.data) {
			const { title, description: desc } = networkAwareError(result);
			toast.error(title, { description: desc });
		} else {
			addSelectedTarget(result.data);
			edgeTargetSearch = '';
			toast(`“${result.data.name}” created`);
			const offered = await lookForNewItem(
				result.data,
				'The connection is made when you press Connect item.'
			);
			if (offered) {
				// So closing the dialog does not return to the box and open its list again.
				(document.activeElement as HTMLElement | null)?.blur();
				edgeTargetOpen = false;
			}
		}
		creatingTarget = false;
	}

	/** Read the new item again after its review, to show it by what it is now called. */
	async function refreshNewItem(id: string) {
		if (id === nodeId) {
			sourcesVersion++;
			return refreshItem();
		}
		const result = await getNode({ path: { node_id: id } });
		const made = result.data;
		if (!made) return;
		selectedTargets = selectedTargets.map((t) => (t.id === id ? made : t));
		otherNodes = otherNodes.map((t) => (t.id === id ? made : t));
	}

	// Autocomplete for relationship types
	let edgeTypeOpen = $state(false);
	function chooseReading(choice: ConnectionChoice) {
		newEdgeType = choice.typeSlug;
		newEdgeReverse = choice.reverse;
		edgeTypeSearch = choice.label;
		newEdgeRows = [];
	}

	// Coming back online, or Retry in the banner, reloads an item that had failed.
	$effect(() => {
		void offlineController.retryCount;
		untrack(() => {
			if (loadFailed) void load();
		});
	});

	async function load() {
		loading = true;
		notFound = false;
		loadFailed = false;
		newItem = null;
		const [nodeResult, edgesResult, edgeTypesResult, nodeTypesResult] = await Promise.all([
			getNode({ path: { node_id: nodeId } }),
			listEdges({ query: { node_id: nodeId, limit: 100 } }),
			listEdgeTypes({ query: { limit: 100 } }),
			fetchAllNodeTypes()
		]);

		if (nodeResult.response?.status === 404 || nodeResult.response?.status === 422) {
			notFound = true;
			loading = false;
			return;
		}

		if (nodeResult.error || !nodeResult.data) {
			loadFailed = true;
			loading = false;
			return;
		}

		node = nodeResult.data;
		name = node.name;
		description = node.description ?? '';
		tags = node.tags;
		edges = edgesResult.data ?? [];
		// Only the items on the other end of a connection are read, to name them.
		otherNodes = (await fetchItemsById(edges.map(otherNodeId))).filter(
			(candidate) => candidate.id !== nodeId
		);
		edgeTypes = asApplied(edgeTypesResult.data ?? []);
		nodeTypes = nodeTypesResult ?? [];
		// nodeSchema is a $derived and hasn't reacted to the nodeTypes assignment above
		// yet within this synchronous block, so use schemaOfType (reads nodeTypes directly)
		// rather than nodeSchema here.
		extraSchema = (node.extra_schema as AttributesSchema | null) ?? null;
		attributeRows = attributesToRows(
			node.attributes,
			mergeAttributeSchemas(schemaOfType(node.type), extraSchema)
		);
		draft = auth.user ? readDraft<ItemEditDraft>(auth.user.id, draftKey) : null;
		loading = false;
	}

	/** Read the item again after a review filled it in or put it back, without the skeleton. */
	// A place offered by a photo and accepted is read back.
	let placesSeen = photoPlaces.set;
	$effect(() => {
		if (photoPlaces.set === placesSeen) return;
		placesSeen = photoPlaces.set;
		untrack(() => {
			void refreshItem();
			void refreshEditedEdge();
		});
	});

	/** Read the connection being edited again, so a place set from its photo is not saved over. */
	async function refreshEditedEdge() {
		const editing = editingEdge;
		if (!editing) return;
		const result = await getEdge({ path: { edge_id: editing.id } });
		if (!result.data || editingEdge?.id !== editing.id) return;
		edges = edges.map((e) => (e.id === editing.id ? result.data! : e));
		editingEdge = result.data;
	}

	/** Read the connections again after an undo changed them, without the skeleton. */
	async function refreshEdges() {
		const result = await listEdges({ query: { node_id: nodeId, limit: 100 } });
		if (result.error || !result.data) return;
		edges = result.data;
		otherNodes = (await fetchItemsById(edges.map(otherNodeId))).filter(
			(candidate) => candidate.id !== nodeId
		);
	}

	async function refreshItem() {
		const [result, types] = await Promise.all([
			getNode({ path: { node_id: nodeId } }),
			fetchAllNodeTypes()
		]);
		if (result.error || !result.data) return;
		node = result.data;
		name = node.name;
		description = node.description ?? '';
		tags = node.tags;
		// The item's own fields and the types may have changed too, and the rows are read
		// against them, so they are read again with the item.
		extraSchema = (node.extra_schema as AttributesSchema | null) ?? null;
		if (types) nodeTypes = types;
		attributeRows = attributesToRows(
			node.attributes,
			mergeAttributeSchemas(schemaOfType(node.type), extraSchema)
		);
	}

	/** What to keep if the session ends now: only an edit that changed something. */
	function snapshot(): ItemEditDraft | null {
		if (mode !== 'edit' || !node) return null;
		const current = { name, description, tags, attributeRows, extraSchema };
		const savedExtra = (node.extra_schema as AttributesSchema | null) ?? null;
		const saved = {
			name: node.name,
			description: node.description ?? '',
			tags: node.tags,
			attributeRows: attributesToRows(
				node.attributes,
				mergeAttributeSchemas(nodeSchema, savedExtra)
			),
			extraSchema: savedExtra
		};
		if (JSON.stringify(current) === JSON.stringify(saved)) return null;
		return { ...current, base: node.updated_at };
	}

	$effect(() => registerDraft(draftKey, snapshot));

	function forgetDraft() {
		draft = null;
		if (auth.user) clearDraft(auth.user.id, draftKey);
	}

	function restoreDraft() {
		if (!draft) return;
		({ name, description, tags, attributeRows, extraSchema } = draft);
		forgetDraft();
		mode = 'edit';
	}

	$effect(() => {
		void load();
	});

	let isExample = $state(false);
	$effect(() => {
		const id = nodeId;
		void loadExampleIds().then((ids) => (isExample = ids.items.has(id)));
	});

	function schemaOfType(slug: string | null | undefined): AttributesSchema | null {
		return effectiveSchema(nodeTypes.find((nt) => nt.slug === slug));
	}

	function otherNodeId(edge: EdgeResponse): string {
		return edge.source_id === nodeId ? edge.target_id : edge.source_id;
	}

	function labelOf(key: string): string {
		const merged = mergeAttributeSchemas(nodeSchema, extraSchema);
		return merged?.properties?.[key]?.title ?? key;
	}

	// Changing the type never deletes values; this only decides whether to ask first.
	function requestType(slug: string | null) {
		if (!node || slug === (node.type ?? null)) return;
		const impact = retypeImpact(
			rowsToAttributes(attributeRows, mergeAttributeSchemas(nodeSchema, extraSchema)),
			slug ? schemaOfType(slug) : null,
			extraSchema
		);
		if (impact.clashes.length > 0) {
			const names = impact.clashes.map(labelOf).join(', ');
			toast.error("Can't change the type", {
				description: `This item already has its own field called ${names}, which the new type also defines. Remove or rename that field first.`
			});
			typePickerKey++;
			return;
		}
		if (impact.orphaned.length > 0) {
			pendingType = { slug, orphaned: impact.orphaned.map(labelOf) };
			return;
		}
		void applyType(slug);
	}

	function cancelType() {
		pendingType = null;
		typePickerKey++;
	}

	async function applyType(slug: string | null, undoing = false) {
		if (!node) return;
		const previous = node.type ?? null;
		settingType = true;
		const result = await updateNode({ path: { node_id: nodeId }, body: { type: slug } });
		settingType = false;
		pendingType = null;
		typePickerKey++;
		if (result.response?.status === 412) {
			toast.error('Edit conflict', {
				description: 'This item was updated elsewhere - refresh to see the latest version.'
			});
			return;
		}
		if (result.error || !result.data) {
			toast.error("Couldn't change item type", { description: errorMessage(result.error) });
			return;
		}
		// Keep any unsaved edits: read them back with the old schema, show them with the new one.
		const edited = rowsToAttributes(attributeRows, mergeAttributeSchemas(nodeSchema, extraSchema));
		node = result.data;
		attributeRows = attributesToRows(
			{ ...result.data.attributes, ...edited },
			mergeAttributeSchemas(schemaOfType(result.data.type), extraSchema)
		);
		toast.success(undoing ? 'Item type restored' : 'Item type changed', {
			action: undoing ? undefined : { label: 'Undo', onClick: () => void applyType(previous, true) }
		});
	}

	async function handleSave(event: SubmitEvent) {
		event.preventDefault();
		saving = true;
		attributeServerErrors = null;
		const result = await updateNode({
			path: { node_id: nodeId },
			body: {
				name,
				description: description || null,
				tags,
				attributes: rowsToAttributes(attributeRows, mergeAttributeSchemas(nodeSchema, extraSchema)),
				extra_schema: extraSchema
			}
		});
		if (result.response?.status === 412) {
			toast.error('Edit conflict', {
				description: 'This item was edited elsewhere - refresh to see the latest version.'
			});
		} else if (result.error || !result.data) {
			const fieldErrors =
				(
					result.error as {
						errors?: Array<{ path?: string; message?: string; keyword?: string; value?: unknown }>;
					} | null
				)?.errors ?? [];
			const placed = serverErrorsToFields(nodeSchema, fieldErrors);
			if (Object.keys(placed).length) {
				attributeServerErrors = placed;
			}
			const { title, description: desc } = networkAwareError(result);
			toast.error(title, { description: desc });
		} else {
			toast.success('Saved');
			node = result.data;
			forgetDraft();
			mode = 'read';
		}
		saving = false;
	}

	function handleCancelEdit() {
		forgetDraft();
		if (node) {
			name = node.name;
			description = node.description ?? '';
			tags = node.tags;
			extraSchema = (node.extra_schema as AttributesSchema | null) ?? null;
			attributeRows = attributesToRows(
				node.attributes,
				mergeAttributeSchemas(nodeSchema, extraSchema)
			);
		}
		mode = 'read';
	}

	$effect(() => {
		if (mode !== 'edit') return;
		// On a touch screen a focused field raises the keyboard before the person has chosen
		// what to change, so focus the form instead and let them tap the field they want.
		if (coarsePointer.current) {
			editFormEl?.focus();
			return;
		}
		nameInputEl?.focus();
		nameInputEl?.select();
	});

	$effect(() => {
		if (mode !== 'read' || !node) return;
		return registerShortcut({
			id: 'item-edit',
			keys: 'e',
			description: 'Edit item',
			group: 'Item',
			handler: (e) => {
				e.preventDefault();
				mode = 'edit';
			}
		});
	});

	$effect(() => {
		if (mode !== 'edit') return;
		return registerShortcut({
			id: 'item-cancel-edit',
			keys: 'Escape',
			description: 'Cancel edit',
			group: 'Item',
			handler: () => handleCancelEdit()
		});
	});

	$effect(() => {
		if (mode !== 'edit') return;
		return registerShortcut({
			id: 'item-save',
			keys: '$mod+s',
			description: 'Save item',
			group: 'Item',
			allowInInputs: true,
			handler: (e) => {
				e.preventDefault();
				editFormEl?.requestSubmit();
			}
		});
	});

	$effect(() => {
		if (mode !== 'edit') return;
		return registerShortcut({
			id: 'item-save-enter',
			keys: '$mod+Enter',
			description: 'Save item',
			group: 'Item',
			allowInInputs: true,
			handler: (e) => {
				e.preventDefault();
				editFormEl?.requestSubmit();
			}
		});
	});

	async function handleDeleteNode() {
		deletingNode = true;
		const result = await deleteNode({ path: { node_id: nodeId } });
		if (result.error) {
			deletingNode = false;
			confirmDeleteNode = false;
			const { title, description: desc } = networkAwareError(result);
			toast.error(title, { description: desc });
			return;
		}
		await goto(resolve('/items'));
	}

	async function handleDuplicated(copy: NodeResponse, retyped: boolean) {
		toast.success('Item duplicated', { description: copy.name });
		await goto(resolve('/items/[id]', { id: copy.id }));
		// A thing newly of this type may be known to the type's sources.
		if (retyped) await lookForNewItem(copy);
	}

	/** Offer to find a new item at its type's sources, where it has any. */
	async function lookForNewItem(item: NodeResponse, note = ''): Promise<boolean> {
		// A failure only skips the offer: the item is made either way.
		const found = await listItemSources({ path: { item_id: item.id } });
		if (!found.data?.length) return false;
		newItem = { item, sources: found.data, note };
		return true;
	}

	function handleShare() {
		if (!node) return;
		const url = absoluteUrl(resolve('/items/[id]', { id: node.id }));
		void shareLinkWithFeedback({ title: node.name, url });
	}

	async function handleToggleFavourite() {
		if (!node) return;
		const newValue = !node.favourite;
		node = { ...node, favourite: newValue };
		const result = await updateNode({ path: { node_id: nodeId }, body: { favourite: newValue } });
		if (result.error || !result.data) {
			node = { ...node, favourite: !newValue };
			const { title, description: desc } = networkAwareError(result);
			toast.error(title, { description: desc });
		} else {
			node = result.data;
		}
	}

	// "Add" under a group starts the connect box with that relationship chosen.
	async function startConnecting(slug: string, reverse: boolean) {
		const reading = edgeChoices.find((c) => c.typeSlug === slug && c.reverse === reverse);
		if (reading) chooseReading(reading);
		else {
			newEdgeType = slug;
			newEdgeReverse = reverse;
			edgeTypeSearch = slug;
			newEdgeRows = [];
		}
		await tick();
		const search = document.getElementById('edge-target');
		search?.scrollIntoView({ block: 'center', behavior: 'smooth' });
		search?.focus({ preventScroll: true });
	}

	// The list stays open with the same search after a pick, so several items, even two with one
	// name, can be picked in a row; the picked ones drop out of it.
	function addSelectedTarget(candidate: NodeResponse) {
		if (selectedTargets.some((t) => t.id === candidate.id)) return;
		selectedTargets = [...selectedTargets, candidate];
	}

	function removeSelectedTarget(id: string) {
		selectedTargets = selectedTargets.filter((t) => t.id !== id);
	}

	async function handleCreateEdge(event: SubmitEvent) {
		event.preventDefault();
		if (selectedTargets.length === 0) {
			toast.error('Please select at least one item to connect to');
			return;
		}
		creatingEdge = true;
		const result = await createEdges({
			body: {
				source_id: nodeId,
				target_ids: selectedTargets.map((t) => t.id),
				type: newEdgeType.trim(),
				reverse: newEdgeReverse,
				again: alreadyJoined.length > 0,
				attributes: rowsToAttributes(
					newEdgeRows,
					edgeTypesById.get(newEdgeType)?.attributes_schema as AttributesSchema | null
				)
			}
		});
		if (result.error || !result.data) {
			const { title, description: desc } = networkAwareError(result);
			toast.error(title, { description: desc });
		} else {
			const { created, skipped } = result.data;
			edges = [...edges, ...created];
			// The new connections' other ends were picked from a search, so they are known already.
			const named = new Set(otherNodes.map((candidate) => candidate.id));
			otherNodes = [...otherNodes, ...selectedTargets.filter((t) => !named.has(t.id))];
			const itemWord = created.length === 1 ? 'item' : 'items';
			const message =
				skipped.length === 0
					? `${created.length} ${itemWord} connected`
					: `${created.length} ${itemWord} connected, ${skipped.length} already connected`;
			toast(message, {
				action: { label: 'Undo', onClick: () => void undoCreateEdges(created) },
				duration: 5000
			});
			newEdgeType = '';
			newEdgeReverse = false;
			selectedTargets = [];
			edgeTargetSearch = '';
			edgeTypeSearch = '';
			newEdgeRows = [];
		}
		creatingEdge = false;
	}

	async function undoCreateEdges(created: EdgeResponse[]) {
		const createdIds = new Set(created.map((e) => e.id));
		edges = edges.filter((e) => !createdIds.has(e.id));
		await Promise.all(
			created.map((edge) => deleteEdge({ path: { edge_id: edge.id } }).catch(() => undefined))
		);
		edgesRemoved += 1;
	}

	function edgeTypeSchemaOf(edge: EdgeResponse): AttributesSchema | null {
		const schema = edgeTypesById.get(edge.type)?.attributes_schema as AttributesSchema | null;
		return schema ?? null;
	}

	function openEditEdge(edge: EdgeResponse, trigger: HTMLElement) {
		editTrigger = trigger;
		editingEdge = edge;
	}

	function closeEditEdge() {
		editingEdge = null;
	}

	async function handleDeleteEdge(edge: EdgeResponse) {
		edges = edges.filter((e) => e.id !== edge.id);
		const result = await deleteEdge({ path: { edge_id: edge.id } });
		if (result.error) {
			edges = [...edges, edge];
			const { title, description: desc } = networkAwareError(result);
			toast.error(title, { description: desc });
			return;
		}
		edgesRemoved += 1;
		toast('Connection removed', {
			action: { label: 'Undo', onClick: () => void restoreRemovedEdge(edge) },
			duration: 5000
		});
	}

	// The removed connection itself comes back, so nothing is left in Recently deleted.
	async function restoreRemovedEdge(edge: EdgeResponse) {
		const result = await restoreEdge({ path: { edge_id: edge.id } });
		if (result.error || !result.data) {
			const { title, description: desc } = networkAwareError(result);
			toast.error(title, { description: desc });
			return;
		}
		edges = [...edges, result.data];
	}
</script>

{#snippet viewFields()}
	{#snippet attrField(key: string, prop: JsonSchemaProperty)}
		{const computed = $derived(computedByKey.get(key))}
		<!-- A computed field has no stored value: the server works it out, and says when it cannot. -->
		{const progress = $derived(fieldProgress(prop, fieldValueOf))}
		{const rawValue = $derived(
			computed
				? computed.value === null
					? undefined
					: computed
				: attributeRows.find((r) => r.key === key)?.value
		)}
		{#if (rawValue !== undefined || progress) && readPropMeta(prop).hide_in_view !== true}
			{const desc = $derived(coreForProp(prop))}
			{const ViewWidget = $derived(desc?.ViewWidget)}
			<!-- A location carries a map, which on a phone needs the whole width. -->
			<div
				class="flex gap-2 {desc?.kind === 'location'
					? 'flex-col items-stretch sm:flex-row sm:items-start'
					: prop.type === 'array'
						? 'items-start'
						: 'items-center'}"
			>
				<span class="w-32 shrink-0 pt-0.5 text-sm text-muted-foreground">
					{prop.title || key}
				</span>
				{const offersCopy = $derived(desc?.kind === 'url' && looksLikeFile(rawValue))}
				<!-- A copy is offered beside the link, or under it where the row is too narrow. -->
				<div
					class="min-w-0 flex-1 text-sm {offersCopy
						? 'flex flex-wrap items-center gap-x-3 gap-y-2'
						: ''}"
				>
					{#if progress}
						<FieldProgress {progress} label={prop.title || key} />
					{:else if ViewWidget}
						<ViewWidget value={rawValue} {prop} roomy />
					{:else if desc?.kind === 'text'}
						<LinkedName name={String(rawValue)} />
					{:else}
						{String(rawValue)}
					{/if}
					{#if offersCopy}
						<SaveLinkCopy
							itemId={nodeId}
							field={key}
							label={prop.title || key}
							onsaved={() => coverVersion++}
						/>
					{/if}
				</div>
			</div>
		{/if}
	{/snippet}

	{#if !loading && (schemaLayout.length > 0 || extraLayout.length > 0)}
		<div class="space-y-2">
			{#if nodeSchema && schemaLayout.length > 0}
				{#each schemaLayout as layoutItem (isSectionItem(layoutItem) ? layoutItem.id : layoutItem.key)}
					{#if isSectionItem(layoutItem)}
						<div class="space-y-1.5 pt-1">
							<p class="text-xs font-medium tracking-wide text-muted-foreground uppercase">
								{layoutItem.section}
							</p>
							<div class="space-y-1.5 rounded-md border border-input/60 bg-muted/20 p-3">
								{#each layoutItem.items as { key } (key)}
									{#if key in nodeSchema.properties}
										{@render attrField(key, nodeSchema.properties[key])}
									{/if}
								{/each}
							</div>
						</div>
					{:else if layoutItem.key in nodeSchema.properties}
						{@render attrField(layoutItem.key, nodeSchema.properties[layoutItem.key])}
					{/if}
				{/each}
			{/if}

			{#if extraSchema && extraLayout.length > 0}
				{#each extraLayout as layoutItem (isSectionItem(layoutItem) ? layoutItem.id : layoutItem.key)}
					{#if !isSectionItem(layoutItem) && layoutItem.key in extraSchema.properties}
						{@render attrField(layoutItem.key, extraSchema.properties[layoutItem.key])}
					{/if}
				{/each}
			{/if}
		</div>
	{/if}
{/snippet}

{#snippet connectionGroup(group: (typeof connectionGroups)[number], level: 'h3' | 'h4')}
	{const addable = $derived(
		edgeChoices.find(
			(c) => c.typeSlug === group.slug && (!group.directed || c.reverse !== group.outgoing)
		)
	)}
	{const shown = $derived(
		expandedGroups.has(group.key) ? group.edges : group.edges.slice(0, GROUP_PREVIEW)
	)}
	<section class="space-y-2" aria-labelledby="group-{group.key}">
		<div class="flex items-center justify-between gap-2">
			<svelte:element this={level} id="group-{group.key}" class="text-sm font-medium">
				{group.label}
				<span class="font-normal text-muted-foreground">{group.edges.length}</span>
			</svelte:element>
			{#if addable}
				<Button
					type="button"
					variant="ghost"
					size="sm"
					onclick={() => startConnecting(group.slug, addable.reverse)}
				>
					<Plus class="size-4" />
					Add<span class="sr-only">: {group.label}</span>
				</Button>
			{/if}
		</div>
		<!-- A row that scrolls sideways on a phone, a grid on wider screens. -->
		<ul
			class="-mx-1 flex snap-x gap-2 overflow-x-auto px-1 pb-1 sm:mx-0 sm:grid sm:grid-cols-[repeat(auto-fill,minmax(9rem,1fr))] sm:overflow-visible sm:px-0"
		>
			{#each shown as edge (edge.id)}
				{const et = $derived(edgeTypesById.get(edge.type))}
				{const other = $derived(nodesById.get(otherNodeId(edge)))}
				<li class="flex sm:min-w-0">
					<ConnectionCard
						repeated={edges.some(
							(e) =>
								e.id !== edge.id && e.type === edge.type && otherNodeId(e) === otherNodeId(edge)
						)}
						itemId={otherNodeId(edge)}
						{other}
						look={itemTypeLook(other?.type, nodeTypes)}
						showSourcePicture={showsSourcePicture(other?.type, nodeTypes)}
						doesNotFit={other !== undefined &&
							!fitsLimits(
								et,
								edge.source_id === nodeId ? node?.type : other.type,
								edge.source_id === nodeId ? other.type : node?.type,
								parentOfType
							)}
						attributes={edge.attributes ?? {}}
						schema={edgeTypeSchemaOf(edge)}
						onedit={(trigger) => openEditEdge(edge, trigger)}
						onremove={() => handleDeleteEdge(edge)}
					/>
				</li>
			{/each}
		</ul>
		{#if group.edges.length > GROUP_PREVIEW}
			<Button
				type="button"
				variant="link"
				size="sm"
				class="px-0"
				onclick={() => toggleGroup(group.key)}
			>
				{expandedGroups.has(group.key) ? 'Show fewer' : `Show all ${group.edges.length}`}
			</Button>
		{/if}
	</section>
{/snippet}

<svelte:head>
	<title>{node?.name ?? 'Item'} - Menagerist</title>
</svelte:head>

{#snippet targetRow(candidate: NodeResponse)}
	<li>
		<button
			type="button"
			class="flex w-full items-center justify-between rounded px-2 py-2.5 text-sm hover:bg-accent sm:py-1.5"
			onmousedown={(e) => {
				e.preventDefault();
				addSelectedTarget(candidate);
			}}
		>
			<span class="flex min-w-0 items-center gap-2">
				<span class="shrink-0">{candidate.name}</span>
				<NodeSummary
					attributes={candidate.attributes}
					computed={candidate.computed}
					schema={schemaOfType(candidate.type)}
					surface="picker"
					size="sm"
				/>
			</span>
			<ItemTypeBadge look={itemTypeLook(candidate.type, nodeTypes)} class="ml-2" compact />
		</button>
	</li>
{/snippet}

<Page width="fluid">
	<BackButton fallback={resolve('/items')} />

	{#if notFound}
		<NotFound backHref={resolve('/items')} />
	{:else if loadFailed}
		<LoadFailed what="this item" onretry={() => void load()} />
	{:else if loading}
		<ItemDetailSkeleton preview={itemPreviewFor(nodeId)} />
	{:else}
		<!-- Cover on the left (sticky), details in the middle, a side panel from 1400px. -->
		<div
			class="grid w-full max-w-[96rem] items-start gap-4 lg:grid-cols-[minmax(16rem,20rem)_minmax(0,1fr)] 2xl:grid-cols-[18rem_minmax(0,1fr)_minmax(18rem,22rem)]"
		>
			<div
				data-testid="item-cover"
				class="lg:sticky lg:top-4 lg:col-start-1 lg:row-span-2 lg:row-start-1"
			>
				{#if node}
					<!-- Per item, so going from one item to another starts its cover afresh. -->
					{#key `${node.id}:${coverVersion}:${headerCoverVersion}`}
						<NodeCover
							nodeId={node.id}
							class="w-full overflow-hidden rounded-xl border bg-card"
							hiRes
							preview={itemPreviewFor(nodeId)?.cover_thumbnail_url ?? null}
							previewSource={showsSourcePicture(node.type, nodeTypes)
								? (itemPreviewFor(nodeId)?.source_picture?.url ?? null)
								: null}
						>
							{#if showsSourcePicture(node.type, nodeTypes)}
								<SourceCover
									nodeId={node.id}
									icon={typeLook.icon}
									colour={typeLook.colour}
									initial={itemPreviewFor(nodeId)?.source_picture ?? null}
									onuploaded={() => coverVersion++}
								/>
							{:else}
								<CoverPlaceholder
									nodeId={node.id}
									icon={typeLook.icon}
									colour={typeLook.colour}
									onuploaded={() => coverVersion++}
								/>
							{/if}
						</NodeCover>
					{/key}
				{/if}
			</div>

			<div data-testid="item-main" class="min-w-0 space-y-4 lg:col-start-2 lg:row-start-1">
				{#if node && reach.inside.length > 0}
					<ItemPath nodeId={node.id} choices={reach.inside} refreshKey={reachKey} />
				{/if}
				{#if draft && node}
					<DraftRestore
						notes={draft.base === node.updated_at
							? []
							: ['This item has been changed since. Saving your changes replaces those.']}
						onrestore={restoreDraft}
						ondiscard={forgetDraft}
					/>
				{/if}
				<Card.Root class="overflow-hidden">
					<Card.Header class="flex flex-row items-start justify-between gap-4 space-y-0">
						<div class="min-w-0 flex-1">
							<div class="flex flex-wrap items-center gap-2">
								<Card.Title class="min-w-0 font-heading text-xl [overflow-wrap:anywhere]">
									{node?.name ?? ''}
								</Card.Title>
								{#if isExample}
									<Badge variant="outline" class="text-muted-foreground">Example</Badge>
								{/if}
							</div>
							<div class="mt-2 max-w-xs space-y-1.5">
								<!-- A type already set is changed while editing; a missing one can be set at once. -->
								{#if node?.type && mode === 'read'}
									<p
										data-testid="item-type"
										class="flex items-center gap-1.5 text-sm text-muted-foreground"
									>
										<TypeIcon icon={typeLook.icon} colour={typeLook.colour} class="text-sm" />
										<span class="sr-only">Item type:</span>
										<span class="min-w-0 truncate">{typeOfNode?.label ?? node.type}</span>
									</p>
								{:else}
									{#if !node?.type}
										<p class="text-xs text-muted-foreground">No item type - pick or create one:</p>
									{/if}
									{#key typePickerKey}
										<TypePicker
											value={node?.type ?? null}
											{nodeTypes}
											allowClear={!!node?.type}
											disabled={settingType}
											oncreate={(type) => (nodeTypes = [...nodeTypes, type])}
											onchange={requestType}
										/>
									{/key}
								{/if}
							</div>
						</div>
						{#if !loading}
							<div class="flex shrink-0 items-center gap-1">
								<Toggle
									pressed={node?.favourite ?? false}
									onPressedChange={handleToggleFavourite}
									aria-label={node?.favourite ? 'Remove from favourites' : 'Add to favourites'}
								>
									<Star class="size-4 {node?.favourite ? 'fill-current' : ''}" />
								</Toggle>
								{#if mode === 'read'}
									<!-- Shown at every width: on a phone the other header actions move to the bar below. -->
									<Button
										type="button"
										variant="ghost"
										size="icon"
										onclick={handleShare}
										aria-label="Share"
									>
										<ShareIcon class="size-4" />
									</Button>
									<Button
										type="button"
										variant="ghost"
										size="icon"
										class="max-md:hidden"
										onclick={() => (duplicateOpen = true)}
										aria-label="Duplicate"
									>
										<Copy class="size-4" />
									</Button>
									<Button
										type="button"
										variant="ghost"
										size="icon"
										class="max-md:hidden"
										disabled={exporting}
										onclick={handleExport}
										aria-label="Export"
									>
										<Download class="size-4" />
									</Button>
									<Button
										type="button"
										variant="ghost"
										size="icon"
										class="max-md:hidden"
										onclick={() => (mode = 'edit')}
										aria-label="Edit"
									>
										<Pencil class="size-4" />
									</Button>
								{/if}
							</div>
						{/if}
					</Card.Header>
					<Card.Content>
						{#if mode === 'edit'}
							<form
								id="item-edit-form"
								class="space-y-4 outline-none"
								tabindex="-1"
								bind:this={editFormEl}
								onsubmit={handleSave}
							>
								<div class="space-y-2">
									<Label for="name">Name</Label>
									<Input id="name" bind:value={name} required bind:ref={nameInputEl} />
								</div>

								<div class="space-y-2">
									<Label for="description">Description</Label>
									<Textarea id="description" bind:value={description} />
								</div>

								<TagsInput bind:tags />

								<AttributesEditor
									bind:rows={attributeRows}
									bind:extraSchema
									schema={nodeSchema}
									supportsExtraFields={true}
									nodeId={node?.id}
									nodeType={nodeTypes.find((nt) => nt.slug === node?.type)}
									inheritedFrom={inheritedFromParent(typeOfNode, nodeTypes)}
									serverErrors={attributeServerErrors}
									onPromoted={load}
								/>

								<div class="flex flex-wrap items-center justify-between gap-2">
									{#if !loading}
										<Button
											type="button"
											variant="destructive"
											disabled={deletingNode}
											onclick={() => (confirmDeleteNode = true)}
										>
											<Trash2 class="size-4" />
											Delete
										</Button>
									{/if}
									<div class="ml-auto flex items-center gap-2 max-md:hidden">
										<Button type="button" variant="outline" onclick={handleCancelEdit}>
											Cancel
										</Button>
										<Button type="submit" disabled={saving || loading}>
											{saving ? 'Saving…' : 'Save changes'}
										</Button>
									</div>
								</div>
							</form>
						{:else}
							<div class="space-y-4">
								{#if node?.description}
									<p class="text-sm whitespace-pre-wrap">{node.description}</p>
								{:else}
									<p class="text-sm text-muted-foreground italic">No description.</p>
								{/if}

								{#if !loading && node}
									<TagList tags={node.tags} />
								{/if}

								{#if !connectionsFirst}
									{@render viewFields()}
								{/if}

								{#if !loading && createdAt && updatedAt}
									<p class="border-t border-input/60 pt-3 text-xs text-muted-foreground">
										<Tooltip.Root>
											<Tooltip.Trigger>
												{#snippet child({ props })}
													<span {...props} tabindex="-1">Added {createdAt.relative}</span>
												{/snippet}
											</Tooltip.Trigger>
											<Tooltip.Content>{createdAt.utc}</Tooltip.Content>
										</Tooltip.Root>
										{#if wasEdited}
											·
											<Tooltip.Root>
												<Tooltip.Trigger>
													{#snippet child({ props })}
														<span {...props} tabindex="-1">Updated {updatedAt.relative}</span>
													{/snippet}
												</Tooltip.Trigger>
												<Tooltip.Content>{updatedAt.utc}</Tooltip.Content>
											</Tooltip.Root>
										{/if}
									</p>
								{/if}
							</div>
						{/if}
					</Card.Content>
				</Card.Root>
			</div>

			<div
				data-testid="item-side"
				class="min-w-0 space-y-4 lg:col-start-2 lg:row-start-2 2xl:col-start-3 2xl:row-start-1"
			>
				{#if node && reach.contents.length > 0}
					<ItemContents
						nodeId={node.id}
						choices={reach.contents}
						refreshKey={reachKey}
						itemTypes={nodeTypes}
					/>
				{/if}
				<!-- Not clipped, so the lists that open under its search fields show whole. -->
				<Card.Root class="overflow-visible">
					<Card.Header>
						<Card.Title class="font-heading">Connected to</Card.Title>
						{#if edges.length > 0}
							<Card.Action>
								<Button
									variant="ghost"
									size="sm"
									class="pointer-coarse:h-11"
									href={resolve(`/explore/connections?start=${nodeId}`)}
								>
									<Waypoints aria-hidden="true" />
									See on the map
								</Button>
							</Card.Action>
						{/if}
					</Card.Header>
					<Card.Content class="space-y-4">
						{#if unconnectedNames.length > 0}
							<p
								data-testid="names-to-connect"
								class="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground"
							>
								{unconnectedNames.length === 1
									? '1 name in this item matches one of your items:'
									: `${unconnectedNames.length} names in this item match your items:`}
								{#if connectableTogether.length > 0}
									<Button
										variant="outline"
										size="sm"
										data-testid="connect-all-names"
										disabled={connectingAll}
										onclick={connectAll}
									>
										{connectableTogether.length === 1
											? 'Connect it'
											: `Connect ${connectableTogether.length}`}
									</Button>
								{:else}
									choose how below.
								{/if}
							</p>
						{/if}
						{#if namingOffers.length > 0}
							<p
								data-testid="names-this"
								class="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground"
							>
								{namingOffers.length === 1
									? '1 of your items names this one:'
									: `${namingOffers.length} of your items name this one:`}
								{#if namingTogether.length > 0}
									<Button
										variant="outline"
										size="sm"
										data-testid="connect-naming"
										disabled={connectingNaming}
										onclick={connectNaming}
									>
										{namingTogether.length === 1
											? 'Connect it'
											: `Connect ${namingTogether.length}`}
									</Button>
								{:else}
									open them to choose how.
								{/if}
							</p>
						{/if}
						{#if edges.length === 0}
							<p class="text-sm text-muted-foreground">No connections yet.</p>
						{:else}
							{#each connectionSections as section (section.key)}
								{#if section.title === null}
									{@render connectionGroup(section.groups[0], 'h3')}
								{:else}
									<section
										class="space-y-3 rounded-xl border bg-muted/30 p-3"
										aria-labelledby="section-{section.key}"
									>
										<h3 id="section-{section.key}" class="font-heading text-sm font-semibold">
											{section.title}
											<span class="font-normal text-muted-foreground">{section.count}</span>
										</h3>
										{#each section.groups as group (group.key)}
											{@render connectionGroup(group, 'h4')}
										{/each}
									</section>
								{/if}
							{/each}
						{/if}

						<Separator />

						<form class="space-y-3" onsubmit={handleCreateEdge}>
							<div class="space-y-2">
								<Label for="edge-type">Connection</Label>
								<div class="relative">
									<Input
										id="edge-type"
										value={edgeTypeOpen ? edgeTypeSearch : (chosenReading?.label ?? newEdgeType)}
										placeholder="e.g. Directed by"
										autocomplete="off"
										oninput={(e) => {
											edgeTypeSearch = (e.target as HTMLInputElement).value;
											// A name typed out in full is that reading; anything else is a new one.
											const named = choiceNamed(edgeChoices, edgeTypeSearch);
											newEdgeType = named?.typeSlug ?? edgeTypeSearch;
											newEdgeReverse = named?.reverse ?? false;
											newEdgeRows = [];
											edgeTypeOpen = true;
										}}
										onfocus={() => {
											edgeTypeOpen = true;
											edgeTypeSearch = newEdgeType;
										}}
										onblur={() => setTimeout(() => (edgeTypeOpen = false), 150)}
									/>
									{#if edgeTypeOpen && listedChoices.length > 0}
										<div
											class="fixed inset-0 z-40 bg-black/40 sm:hidden"
											onmousedown={() => (edgeTypeOpen = false)}
											aria-hidden="true"
										></div>
										<ul
											class="fixed inset-x-0 bottom-0 z-50 max-h-[60dvh] overflow-auto rounded-t-2xl border-t bg-popover p-2 shadow-xl sm:absolute sm:inset-x-auto sm:bottom-auto sm:mt-1 sm:max-h-40 sm:w-full sm:rounded-md sm:border sm:p-1 sm:shadow-md"
										>
											<li class="mx-auto mb-2 h-1.5 w-12 rounded-full bg-muted sm:hidden"></li>
											{#each listedChoices as choice (choice.key)}
												<li>
													<button
														type="button"
														class="flex w-full items-center rounded px-2 py-2.5 text-left text-sm hover:bg-accent sm:py-1.5"
														onmousedown={() => {
															chooseReading(choice);
															edgeTypeOpen = false;
														}}
													>
														{choiceText(choice)}
													</button>
												</li>
											{/each}
										</ul>
									{/if}
								</div>
							</div>

							<div class="space-y-2">
								<Label for="edge-target">{selectedTargets.length > 1 ? 'Items' : 'Item'}</Label>
								{#if selectedTargets.length > 0}
									<ul class="flex flex-wrap gap-1.5">
										{#each selectedTargets as target (target.id)}
											{const look = $derived(itemTypeLook(target.type, nodeTypes))}
											<li>
												<Badge variant="secondary" class="pr-1">
													{#if look}
														<TypeIcon icon={look.icon} colour={look.colour} class="text-sm" />
													{/if}
													<span class="max-w-40 truncate" title={target.name}>{target.name}</span>
													{#if look}
														<span class="sr-only">({look.label})</span>
													{/if}
													<button
														type="button"
														onclick={() => removeSelectedTarget(target.id)}
														aria-label="Remove {target.name}"
														class="relative rounded-full p-0.5 after:absolute after:-inset-2 after:content-[''] hover:bg-foreground/10 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
													>
														<X class="size-3" />
													</button>
												</Badge>
											</li>
										{/each}
									</ul>
								{/if}
								<div class="relative">
									<Input
										id="edge-target"
										bind:value={edgeTargetSearch}
										placeholder="Search items…"
										autocomplete="off"
										oninput={() => (edgeTargetOpen = true)}
										onkeydown={(e) => {
											if (e.key === 'Escape') edgeTargetOpen = false;
										}}
										onfocus={() => (edgeTargetOpen = true)}
										onblur={() => setTimeout(() => (edgeTargetOpen = false), 150)}
									/>
									{#if edgeTargetOpen && (filteredNodes.length > 0 || targetOffer)}
										<div
											class="fixed inset-0 z-40 bg-black/40 sm:hidden"
											onmousedown={() => (edgeTargetOpen = false)}
											aria-hidden="true"
										></div>
										<ul
											class="fixed inset-x-0 bottom-0 z-50 max-h-[60dvh] overflow-auto rounded-t-2xl border-t bg-popover p-2 shadow-xl sm:absolute sm:inset-x-auto sm:bottom-auto sm:mt-1 sm:max-h-52 sm:w-full sm:rounded-md sm:border sm:p-1 sm:shadow-md"
										>
											<li class="mx-auto mb-2 h-1.5 w-12 rounded-full bg-muted sm:hidden"></li>
											{#each filteredNodes as candidate (candidate.id)}
												{@render targetRow(candidate)}
											{/each}
											{#if targetOffer && namesakes.length > 0}
												<li
													class={[
														'px-2 pt-1 pb-1 text-xs text-muted-foreground',
														filteredNodes.length > 0 && 'mt-1 border-t pt-2'
													]}
												>
													You already have “{targetOffer.name}”
												</li>
												{#each namesakes as candidate (candidate.id)}
													{@render targetRow(candidate)}
												{/each}
											{/if}
											{#if targetOffer}
												<ConnectCreateRows
													offer={targetOffer}
													types={nodeTypes}
													divided={filteredNodes.length + namesakes.length > 0}
													another={namesakes.length > 0}
													disabled={creatingTarget || offlineController.offline}
													oncreate={(choice) => void createTarget(choice)}
												/>
											{/if}
										</ul>
									{/if}
								</div>
							</div>

							{#if alreadyJoined.length > 0}
								<p class="text-sm text-muted-foreground">
									Already connected to {alreadyJoined.map((t) => t.name).join(', ')}. This adds
									another, with its own details.
								</p>
							{/if}

							{#if edgeTypesById.get(newEdgeType)?.attributes_schema}
								<div class="space-y-2">
									<p class="text-xs text-muted-foreground">Applies to every connection you add.</p>
									<AttributesEditor
										bind:rows={newEdgeRows}
										schema={edgeTypesById.get(newEdgeType)
											?.attributes_schema as AttributesSchema | null}
									/>
								</div>
							{/if}

							<div class="flex justify-end">
								<Button type="submit" disabled={creatingEdge}>
									{creatingEdge
										? 'Connecting…'
										: selectedTargets.length > 1
											? 'Connect items'
											: 'Connect item'}
								</Button>
							</div>
						</form>
					</Card.Content>
				</Card.Root>
				{#if node && mode !== 'edit'}
					<ItemTimeline
						itemId={node.id}
						itemType={node.type ?? null}
						connected={edges.length > 0}
						refreshKey={timelineKey}
						relationships={edgeTypes}
						itemTypes={nodeTypes}
					/>
				{/if}
				{#if connectionsFirst && mode !== 'edit' && !loading && (schemaLayout.length > 0 || extraLayout.length > 0)}
					<Card.Root data-testid="item-fields-card">
						<Card.Header>
							<Card.Title class="font-heading">Details</Card.Title>
						</Card.Header>
						<Card.Content>
							{@render viewFields()}
						</Card.Content>
					</Card.Root>
				{/if}

				{#if node}
					{#key sourcesVersion}
						<ItemSources
							nodeId={node.id}
							nodeName={node.name}
							typeSlug={node.type ?? null}
							itemVersion={node.updated_at}
							reviewOnOpen={page.url.searchParams.get('enrich')}
							onreviewopened={() =>
								void goto(resolve('/items/[id]', { id: node!.id }), {
									replaceState: true,
									keepFocus: true,
									noScroll: true
								})}
							onchanged={() => void Promise.all([refreshItem(), refreshEdges()])}
						/>
						<!-- Not while editing: an add reads the item again, which would drop unsaved edits. -->
						{#if sourcesPanel && mode !== 'edit'}
							<SourcesPanel
								itemId={node.id}
								version={node.updated_at}
								onChanged={() => void refreshItem()}
							/>
						{/if}
					{/key}
				{/if}

				{#if !loading}
					<ItemCollections itemId={nodeId} />

					<Card.Root>
						<Card.Header>
							<Card.Title class="font-heading">Files</Card.Title>
						</Card.Header>
						<Card.Content>
							{#key coverVersion}
								<MediaGallery
									targetId={nodeId}
									sets={mediaSetsOf(nodeSchema)}
									oncoverchange={() => headerCoverVersion++}
								/>
							{/key}
						</Card.Content>
					</Card.Root>

					<ItemHistory
						{nodeId}
						onchanged={() => {
							// An undo may have put a file back or taken one off.
							coverVersion++;
							headerCoverVersion++;
							void Promise.all([refreshItem(), refreshEdges()]);
						}}
						refreshKey={`${node?.updated_at ?? ''}|${node?.edited_at ?? ''}|${edges.length}`}
						fieldLabel={labelOf}
						fieldProp={(key) => mergeAttributeSchemas(nodeSchema, extraSchema)?.properties?.[key]}
						relationshipLabel={(slug, outgoing) => {
							const type = edgeTypesById.get(slug);
							if (!type) return slug;
							return outgoing ? type.label : (reverseName(type) ?? type.label);
						}}
					/>
				{/if}
			</div>
		</div>

		<!-- On a phone the header actions scroll away on a long item, so the actions that matter
		     follow the thumb. The header and form buttons cover wider screens. -->
		{#if !loading && node}
			<div
				data-testid="item-action-bar"
				class="sticky bottom-2 z-30 mt-4 flex gap-2 rounded-2xl border bg-background/95 p-2 shadow-lg backdrop-blur md:hidden"
			>
				{#if mode === 'read'}
					<Button
						type="button"
						variant="outline"
						class="flex-1 pointer-coarse:h-11"
						onclick={() => (duplicateOpen = true)}
					>
						<Copy class="size-4" />
						Duplicate
					</Button>
					<Button
						type="button"
						variant="outline"
						class="flex-1 pointer-coarse:h-11"
						disabled={exporting}
						onclick={handleExport}
					>
						<Download class="size-4" />
						Export
					</Button>
					<Button type="button" class="flex-1 pointer-coarse:h-11" onclick={() => (mode = 'edit')}>
						<Pencil class="size-4" />
						Edit
					</Button>
				{:else}
					<Button
						type="button"
						variant="outline"
						class="flex-1 pointer-coarse:h-11"
						onclick={handleCancelEdit}
					>
						Cancel
					</Button>
					<Button
						type="submit"
						form="item-edit-form"
						class="flex-1 pointer-coarse:h-11"
						disabled={saving}
					>
						{saving ? 'Saving…' : 'Save changes'}
					</Button>
				{/if}
			</div>
		{/if}
	{/if}
</Page>

<EditConnectionDialog
	edge={editingEdge}
	schema={edgeSchema}
	heading={editHeading}
	returnFocusTo={editTrigger}
	onsaved={(saved) => {
		edges = edges.map((e) => (e.id === saved.id ? saved : e));
		editingEdge = null;
	}}
	onclose={closeEditEdge}
/>

<ExportFlow bind:request={exportRequest} bind:busy={exporting} />

<ConfirmDialog
	open={pendingType !== null}
	title="Change item type?"
	destructive={false}
	busy={settingType}
	busyLabel="Changing…"
	confirmLabel="Change type"
	onOpenChange={(v) => !v && cancelType()}
	onConfirm={() => pendingType && applyType(pendingType.slug)}
>
	{#snippet description()}
		Some values have no field in {pendingType?.slug ? 'the new type' : 'a typeless item'}:
		<strong>{pendingType?.orphaned.join(', ')}</strong>. They stay on the item and show as plain
		fields, and nothing is deleted.
	{/snippet}
</ConfirmDialog>

{#if node}
	<DuplicateItemDialog
		open={duplicateOpen}
		{node}
		types={nodeTypes}
		{edgeTypes}
		onOpenChange={(v) => (duplicateOpen = v)}
		onDuplicated={handleDuplicated}
	/>
{/if}

<ConfirmDialog
	open={confirmDeleteNode}
	title="Delete item?"
	description={node ? `"${node.name}" and its connections will be permanently deleted.` : undefined}
	busy={deletingNode}
	busyLabel="Deleting…"
	confirmLabel="Delete"
	onOpenChange={(v) => (confirmDeleteNode = v)}
	onConfirm={handleDeleteNode}
/>

{#if newItem}
	{#key newItem.item.id}
		<NewItemSources
			itemId={newItem.item.id}
			itemName={newItem.item.name}
			initialSources={newItem.sources}
			note={newItem.note}
			onchanged={() => newItem && void refreshNewItem(newItem.item.id)}
		/>
	{/key}
{/if}
