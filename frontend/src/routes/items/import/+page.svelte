<script lang="ts">
	import { familyLabel, inFamilyOrder } from '$lib/edge-types';
	import { onDestroy } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { toast } from 'svelte-sonner';
	import {
		createSavedMapping,
		deleteItemImportFile,
		deleteSavedMapping,
		fitSavedMappings,
		getItemImportFile,
		importItemImportFile,
		inspectItemImportFile,
		listSavedMappings,
		planItemImportFile,
		updateSavedMapping,
		uploadItemImportFile,
		type ConnectionEnd,
		type DayMonthOrder,
		type ExtraFieldKind,
		type ImportKind,
		type ImportOptionsBody,
		type ItemImportInspectionResponse,
		type ItemImportPlanResponse,
		type ItemImportResponse,
		type MappingFitResponse,
		type NameLookup,
		type SavedMappingResponse
	} from '$lib/api/client';
	import { deferDelete, UNDO_WINDOW_MS, type DeferredDelete } from '$lib/deferred-delete';
	import { Input } from '$lib/components/ui/input/index.js';
	import { errorMessage, uploadErrorMessage } from '$lib/api/errors';
	import * as Breadcrumb from '$lib/components/ui/breadcrumb/index.js';
	import BundleImport from '$lib/components/bundle-import.svelte';
	import EarlierImports from '$lib/components/earlier-imports.svelte';
	import CollapsibleSection from '$lib/components/collapsible-section.svelte';
	import FileDrop from '$lib/components/file-drop.svelte';
	import ImportPictures from '$lib/components/import-pictures.svelte';
	import ImportResult from '$lib/components/import-result.svelte';
	import Page from '$lib/components/page.svelte';
	import PlanPreview from '$lib/components/plan-preview.svelte';
	import ProgressPanel from '$lib/components/progress-panel.svelte';
	import { pollProgress } from '$lib/progress';
	import TypePicker from '$lib/components/type-picker.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import SuggestInput from '$lib/components/suggest-input.svelte';
	import { getCore } from '$lib/field-types';
	import { addressLookup } from '$lib/field-types/location/map-source';
	import { fieldNameSuggestions, matchItemField } from '$lib/field-suggestions';
	import { fetchItemFields, type ItemField } from '$lib/item-fields';
	import { NativeSelect, NativeSelectOption } from '$lib/components/ui/native-select/index.js';
	import {
		addedText,
		assignTarget,
		choicesFrom,
		choicesFromSaved,
		CONNECT,
		connectColumn,
		connectionEntries,
		connectionsReady,
		DATE_ORDERS,
		deletedRows,
		encodingName,
		fieldTitles,
		fitProblems,
		hasName,
		importText,
		KEEP,
		namesakeRows,
		keepColumn,
		keptDetails,
		KEPT_KINDS,
		keyColumns,
		keyFieldFor,
		mappingEntries,
		MAX_CONNECTED,
		MAX_KEPT,
		filesText,
		namedToCreate,
		pictureTargets,
		renameKept,
		rowEndOptions,
		rowsAndColumns,
		savedKeyColumn,
		savedSettings,
		setKeptKind,
		targetOptions,
		uploadType,
		waitingText,
		type ColumnChoice
	} from '$lib/csv-import';
	import { formatSize } from '$lib/format-size';
	import { LISTED } from '$lib/import-plan';
	import { loadItemTypes } from '$lib/palette-sources';
	import { ConnectionLookups } from '$lib/query/connection-lookups.svelte';

	// Three steps on one page: choose the file and the item type, match columns to fields, then
	// preview what would be added. The file is uploaded once and named by its id after that;
	// adding the items runs on the server, which this page follows until it ends.
	// A file Menagerist exported says what it holds, so it skips the matching (`bundle`). A zip can be
	// one, or a CSV with its pictures, and only the server can tell: until it has, `kind` is null.
	type Step = 'choose' | 'match' | 'preview' | 'adding' | 'bundle';

	const SEPARATORS = [
		{ value: ',', label: 'Comma' },
		{ value: ';', label: 'Semicolon' },
		{ value: '|', label: 'Pipe' }
	];
	const SAMPLES = 3;
	// Rows deleted after importing, listed one by one before "and N more".
	const DELETED_SHOWN = 20;
	const MISSING: { value: NameLookup; label: string }[] = [
		{ value: 'create', label: 'Add one with just the name' },
		{ value: 'skip', label: 'Leave the connection out' }
	];

	let step = $state<Step>('choose');
	let file = $state<File | null>(null);
	// What the server found the file to be, or what it can only be.
	let kind = $state<ImportKind | null>(null);
	const exported = $derived(kind === 'bundle');
	const undecided = $derived(file !== null && kind === null);
	const steps = $derived(
		exported ? ['Choose file', 'Preview'] : ['Choose file', 'Match columns', 'Preview']
	);
	// Adding stays on the preview step in the breadcrumb.
	const stepIndex = $derived(step === 'choose' ? 0 : step === 'match' ? 1 : steps.length - 1);
	// The uploaded copy of `file`, once it has gone to the server.
	let fileId = $state<string | null>(null);
	let left = false;
	// Adding has been asked for, so the file may be the server's even if no answer came.
	let asked = false;
	// An uploaded export, which `BundleImport` looks after once it has it.
	let bundleId = $state<string | null>(null);
	// The import adding the items, as last read back.
	let running = $state<ItemImportResponse | null>(null);
	let itemType = $state<string | null>(null);
	let pickerRound = $state(0);
	let separator = $state(',');
	let dateOrder = $state<DayMonthOrder>('day_first');
	let inspection = $state<ItemImportInspectionResponse | null>(null);
	let choices = $state<ColumnChoice[]>([]);
	let plan = $state<ItemImportPlanResponse | null>(null);
	// The extra details the type's items already have, for naming a kept column after one.
	let itemFields = $state<ItemField[]>([]);
	let loading = $state(false);
	let busy = $state(false);
	let fileError = $state<string | null>(null);
	let planError = $state<string | null>(null);
	// The column that recognises rows imported before, and the keys of deleted rows to bring back.
	let keyColumn = $state<string | null>(null);
	let restore = $state<string[]>([]);
	// Rows that share a name with an item the person has, which they chose not to add.
	let leaveOut = $state<string[]>([]);
	// Whether the file is everything the source has, so rows gone from it can be listed.
	let wholeSource = $state(false);
	// Keys of items the file no longer has that the person ticked to delete.
	let deleteMissing = $state<string[]>([]);
	// The person's connection types, loaded once a column is connected.
	const lookups = new ConnectionLookups();
	// Whether the person has saved a mapping, so a CSV is worth trying them on as soon as it is chosen.
	let hasMappings = $state(false);
	void listSavedMappings({ query: { limit: 1 } }).then((r) => (hasMappings = !!r.data?.length));
	// Why the item type was chosen for the person, or why it was not.
	let typeNote = $state<string | null>(null);
	// The saved mappings this file can use, full fits first, and the one in use.
	let fits = $state<MappingFitResponse[]>([]);
	let applied = $state<MappingFitResponse | null>(null);
	// The person's own list separator while a saved mapping's is in use.
	let separatorBefore: string | null = null;
	const problems = $derived(applied ? fitProblems(applied) : []);
	// Saving the matching under a name, from the preview.
	let saveOpen = $state(false);
	let saveName = $state('');
	let saveError = $state<string | null>(null);
	let savingMapping = $state(false);
	let typeMappings = $state<SavedMappingResponse[]>([]);
	const tidyName = (name: string) => name.trim().split(/\s+/).join(' ');
	const replacing = $derived(
		typeMappings.find((m) => m.name.toLowerCase() === tidyName(saveName).toLowerCase()) ?? null
	);
	// Deletes waiting out their Undo window; leaving the page sends them at once.
	const pendingDeletes: { pending: DeferredDelete; toastId: string | number }[] = [];

	let lookupOn = $state(false);
	void addressLookup().then((on) => (lookupOn = on));

	const options = $derived(
		inspection
			? targetOptions(inspection.fields, lookupOn, !!inspection.files || !!inspection.fetches_links)
			: []
	);
	const kept = $derived(keptDetails(choices));
	// Every kept detail needs a name, as every item does.
	const named = $derived(hasName(choices) && kept.every((detail) => detail.title.trim() !== ''));
	const connected = $derived(choices.filter((choice) => choice.connect).length);
	// Every connected column needs its connection type and the other item's type, too.
	const ready = $derived(named && connectionsReady(choices));
	// A blocked run adds nothing, so it lists no items as about to be added.
	// A row left out is listed with the others sharing a name, so not again as skipped.
	const shown = $derived(
		plan && !plan.ready
			? { ...plan, entities: [] }
			: plan && {
					...plan,
					entities: plan.entities.filter((e) => !(e.action === 'skip' && leaveOut.includes(e.ref)))
				}
	);
	const keyChoices = $derived(keyColumns(choices, pictureTargets(inspection?.fields ?? [])));
	// A column matched elsewhere since it was chosen no longer recognises rows.
	const activeKey = $derived(
		keyColumn !== null && keyChoices.includes(keyColumn) ? keyColumn : null
	);
	const titles = $derived(inspection ? fieldTitles(choices, inspection.fields) : {});
	const deleted = $derived(plan ? deletedRows(plan, restore) : []);
	const namesakes = $derived(plan ? namesakeRows(plan, leaveOut) : []);
	// Whether some rows are items the person has already, which can still get new pictures.
	const recognised = $derived(
		// Not the items a connected column names, or those the file no longer has.
		plan?.entities.some((e) => e.ref.startsWith('row-') && !!e.matched_id && !e.deleted) ?? false
	);
	const toCreate = $derived(plan?.ready ? namedToCreate(plan) : []);

	/** A different file or item type means the old matching no longer applies. */
	function startAgain() {
		inspection = null;
		choices = [];
		plan = null;
		fileError = null;
		planError = null;
		keyColumn = null;
		restore = [];
		wholeSource = false;
		deleteMissing = [];
		typeNote = null;
		fits = [];
		applied = null;
		restoreSeparator();
		saveOpen = false;
	}

	/** Remove the uploaded copy of a file the person moved on from; it would expire anyway. */
	function discardUpload() {
		if (fileId) void deleteItemImportFile({ path: { file_id: fileId } });
		fileId = null;
	}

	// Leaving before adding the items removes the uploaded copy; once queued it is the server's.
	onDestroy(() => {
		left = true;
		if (!asked) discardUpload();
		for (const { pending, toastId } of pendingDeletes) {
			// Once sent, the delete can no longer be undone, so its toast must not offer it.
			toast.dismiss(toastId);
			void pending.flush().catch(() => {});
		}
	});

	/** What a file is by its type alone, or null for a zip, which has to be looked into. */
	function kindByName(chosen: File): ImportKind | null {
		const type = uploadType(chosen);
		if (type === null) return 'csv';
		return type === 'application/json' ? 'bundle' : null;
	}

	function chooseFile(files: FileList | File[]) {
		discardUpload();
		file = files[0] ?? null;
		kind = file ? kindByName(file) : null;
		startAgain();
		if (file && kind === 'csv' && hasMappings && !itemType) void suggestType(file);
	}

	/**
	 * Try the person's saved mappings on a CSV as soon as it is chosen. When the mappings of exactly
	 * one item type fit it fully, that type is chosen; of more, none is, and the note says why.
	 */
	async function suggestType(chosen: File) {
		const id = await uploaded(chosen);
		if (!id || file !== chosen || itemType) return;
		const result = await fitSavedMappings({ path: { file_id: id } });
		if (file !== chosen || !result.data) return;
		suggested = { fileId: id, fits: result.data };
		if (itemType) return;
		const full = result.data.filter((f) => f.fit === 'full');
		const types = new Set(full.map((f) => f.mapping.item_type));
		if (types.size === 1) {
			itemType = full[0].mapping.item_type;
			typeNote = `Your “${full[0].mapping.name}” mapping fits this file, so its item type is chosen.`;
		} else if (types.size > 1) {
			const names = full.map((f) => `“${f.mapping.name}”`).join(', ');
			typeNote = `Mappings for different item types fit this file (${names}), so choose the type.`;
		}
	}

	// The upload under way, and the file it is for: another file chosen meanwhile starts its own.
	// What fitted the file across every type, so choosing the type needs no second request.
	let suggested: { fileId: string; fits: MappingFitResponse[] } | null = null;

	let uploading: { file: File; done: Promise<string | null> } | null = null;

	/** Upload the chosen file once; later steps name it by id. */
	function uploaded(chosen: File): Promise<string | null> {
		if (fileId) return Promise.resolve(fileId);
		if (uploading?.file !== chosen) {
			const done = upload(chosen).finally(() => {
				if (uploading?.done === done) uploading = null;
			});
			uploading = { file: chosen, done };
		}
		return uploading.done;
	}

	async function upload(chosen: File): Promise<string | null> {
		const type = uploadType(chosen);
		const result = await uploadItemImportFile({
			body: chosen,
			headers: {
				'X-Filename': encodeURIComponent(chosen.name),
				...(type && { 'Content-Type': type })
			}
		});
		if (result.error || !result.data) {
			if (file === chosen) fileError = uploadErrorMessage(result);
			return null;
		}
		// Gone from the page, or another file chosen while this one went up.
		if (left || file !== chosen) {
			void deleteItemImportFile({ path: { file_id: result.data.id } });
			return null;
		}
		fileId = result.data.id;
		kind = result.data.kind;
		return fileId;
	}

	async function readFile() {
		if (!file || loading || ((kind === 'csv' || kind === 'csv_zip') && !itemType)) return;
		loading = true;
		fileError = null;
		const wasUndecided = undecided;
		const id = await uploaded(file);
		if (!id) {
			loading = false;
			return;
		}
		if (exported) {
			loading = false;
			bundleId = id;
			fileId = null;
			step = 'bundle';
			return;
		}
		// The zip turned out to hold a CSV, so its item type is asked for now: one still chosen from an
		// earlier file has not been on screen for this one.
		if (!itemType || wasUndecided) {
			loading = false;
			return;
		}
		// The type's existing details come with the file, so a kept column can join one at once.
		const [result, fields, fitted] = await Promise.all([
			inspectItemImportFile({ path: { file_id: id }, body: { item_type: itemType } }),
			fetchItemFields(itemType),
			fitsFor(id, itemType)
		]);
		loading = false;
		if (result.error || !result.data) {
			fileError = uploadErrorMessage(result);
			return;
		}
		inspection = result.data;
		choices = choicesFrom(result.data.suggested_mapping);
		// Suggestions only; the import works the same without them.
		itemFields = fields ?? [];
		dateOrder = result.data.day_month_order ?? 'day_first';
		fits = fitted;
		applied = null;
		// A mapping that fits fully is used at once; one that fits partly only offered.
		if (fits[0]?.fit === 'full') useMapping(fits[0]);
		step = 'match';
	}

	/** The saved mappings that fit the file for `type`, asking the server only if it has not been. */
	async function fitsFor(id: string, type: string): Promise<MappingFitResponse[]> {
		if (suggested?.fileId === id) return suggested.fits.filter((f) => f.mapping.item_type === type);
		if (!hasMappings) return [];
		const result = await fitSavedMappings({ path: { file_id: id }, query: { item_type: type } });
		return result.data ?? [];
	}

	/** Match the columns as a saved mapping does, leaving what it cannot use to be matched again. */
	function useMapping(fit: MappingFitResponse) {
		if (!inspection) return;
		const settings = fit.mapping.settings;
		choices = choicesFromSaved(inspection.headers, settings, fit);
		separatorBefore ??= separator;
		separator = settings.list_separator;
		dateOrder = settings.day_month_order;
		keyColumn = savedKeyColumn(choices, settings.key_field);
		if (settings.connections.length > 0) void lookups.loadRelationships();
		applied = fit;
	}

	/** Put back the list separator the person had before a saved mapping set its own. */
	function restoreSeparator() {
		if (separatorBefore !== null) separator = separatorBefore;
		separatorBefore = null;
	}

	/** Go back to matching by the columns' names. */
	function stopUsingMapping() {
		if (!inspection) return;
		applied = null;
		restoreSeparator();
		choices = choicesFrom(inspection.suggested_mapping);
		dateOrder = inspection.day_month_order ?? 'day_first';
		keyColumn = null;
	}

	function chooseMapping(id: string) {
		const fit = fits.find((f) => f.mapping.id === id);
		if (fit) useMapping(fit);
		else stopUsingMapping();
	}

	/** Delete the mapping in use, with Undo: nothing is sent until the window ends. */
	function deleteMapping(fit: MappingFitResponse) {
		const at = fits.indexOf(fit);
		const forFile = fileId;
		// Only into the list it came from: another file or type has not been checked against it.
		const putBack = () => {
			if (fileId === forFile && itemType === fit.mapping.item_type) {
				fits = [...fits.slice(0, at), fit, ...fits.slice(at)];
			}
		};
		stopUsingMapping();
		fits = fits.filter((f) => f !== fit);
		const pending = deferDelete(async () => {
			const result = await deleteSavedMapping({ path: { mapping_id: fit.mapping.id } });
			if (result.error) {
				putBack();
				toast.error("Couldn't delete the mapping", { description: errorMessage(result.error) });
			}
		});
		const toastId = toast.success(`Deleted “${fit.mapping.name}”`, {
			duration: UNDO_WINDOW_MS,
			action: {
				label: 'Undo',
				onClick: () => {
					pending.undo();
					putBack();
				}
			}
		});
		pendingDeletes.push({ pending, toastId });
	}

	async function openSave() {
		saveOpen = true;
		saveError = null;
		saveName = applied?.mapping.name ?? '';
		const result = await listSavedMappings({ query: { item_type: itemType!, limit: 100 } });
		typeMappings = result.data ?? [];
	}

	/** Keep the matching under its name, replacing the type's mapping of that name. */
	async function saveMapping(event: SubmitEvent) {
		event.preventDefault();
		const name = tidyName(saveName);
		if (!name || savingMapping || !itemType) return;
		savingMapping = true;
		saveError = null;
		const settings = savedSettings(importOptions());
		const result = replacing
			? await updateSavedMapping({ path: { mapping_id: replacing.id }, body: { name, settings } })
			: await createSavedMapping({ body: { name, item_type: itemType, settings } });
		savingMapping = false;
		if (result.error) {
			saveError = errorMessage(result.error);
			return;
		}
		saveOpen = false;
		hasMappings = true;
		toast.success(`Saved “${name}”`, {
			description: 'Files like this one are matched the same way from now on.'
		});
	}

	function samples(column: string): string {
		const values = (inspection?.sample_rows ?? [])
			.map((row) => row[column]?.trim())
			.filter((value): value is string => !!value)
			.slice(0, SAMPLES);
		return values.length > 0 ? values.join(' · ') : 'Nothing in the first rows';
	}

	function targetOf(choice: ColumnChoice): string {
		if (choice.connect) return CONNECT;
		return choice.extra ? KEEP : (choice.target ?? '');
	}

	function choose(column: string, value: string) {
		if (value === CONNECT) {
			choices = connectColumn(choices, column);
			void lookups.loadRelationships();
			return;
		}
		if (value !== KEEP) {
			choices = assignTarget(choices, column, value || null);
			return;
		}
		choices = keepColumn(choices, column, inspection?.column_kinds?.[column] ?? 'text');
		// A header that names a detail the items already have joins it from the start.
		if (matchItemField(column, itemFields, KEPT_KINDS)) nameKept(column, column);
	}

	const kindLabel = (kind: ExtraFieldKind) => getCore(kind)?.label ?? kind;
	const nameSuggestions = $derived(fieldNameSuggestions(itemFields, KEPT_KINDS));

	/** A name the type's items already use joins that detail: same key, same kind. */
	function nameKept(column: string, title: string) {
		const match = matchItemField(title, itemFields, KEPT_KINDS);
		choices = renameKept(
			choices,
			column,
			title,
			match && { key: match.key, kind: match.kind as ExtraFieldKind }
		);
	}

	const joined = (key: string | undefined) =>
		key === undefined ? undefined : itemFields.find((field) => field.key === key);

	const relationshipOf = (slug: string | null) =>
		lookups.relationships?.find((relationship) => relationship.slug === slug);

	function importOptions(): ImportOptionsBody {
		const fieldKeys = (inspection?.fields ?? []).map((f) => f.key);
		return {
			item_type: itemType!,
			mapping: mappingEntries(choices, fieldKeys),
			list_separator: separator,
			day_month_order: dateOrder,
			key_field: keyFieldFor(choices, fieldKeys, activeKey),
			restore,
			leave_out: leaveOut,
			whole_source: wholeSource && activeKey !== null,
			delete_missing: wholeSource ? deleteMissing : [],
			connections: connectionEntries(choices)
		};
	}

	async function showPreview() {
		if (!fileId || !itemType || !ready) return;
		step = 'preview';
		plan = null;
		restore = [];
		leaveOut = [];
		deleteMissing = [];
		await planAgain();
	}

	/** Work the preview out again; the one shown stays until the new one arrives. */
	async function planAgain() {
		if (!fileId) return;
		planError = null;
		loading = true;
		const result = await planItemImportFile({ path: { file_id: fileId }, body: importOptions() });
		loading = false;
		if (result.error || !result.data) {
			planError = uploadErrorMessage(result);
			return;
		}
		plan = result.data;
	}

	function bringBack(key: string, on: boolean) {
		restore = on ? [...restore, key] : restore.filter((k) => k !== key);
		void planAgain();
	}

	function chooseDelete(keys: string[], on: boolean) {
		const rest = deleteMissing.filter((key) => !keys.includes(key));
		deleteMissing = on ? [...rest, ...keys] : rest;
		void planAgain();
	}

	function leaveRowsOut(refs: string[], out: boolean) {
		const rest = leaveOut.filter((ref) => !refs.includes(ref));
		leaveOut = out ? [...rest, ...refs] : rest;
		void planAgain();
	}

	function bringAllBack() {
		restore = deleted.map((row) => row.key);
		void planAgain();
	}

	async function addItems() {
		if (busy || !fileId || !itemType) return;
		busy = true;
		asked = true;
		const result = await importItemImportFile({ path: { file_id: fileId }, body: importOptions() });
		// Asked twice, as when the first answer was lost, the server says it is already on its way.
		const current = result.data ?? (await readImport(fileId));
		busy = false;
		if (!current || current.status === 'uploaded') {
			if (current) asked = false;
			toast.error("Couldn't add the items", { description: errorMessage(result.error) });
			return;
		}
		running = current;
		step = 'adding';
	}

	async function readImport(id: string): Promise<ItemImportResponse | null> {
		const result = await getItemImportFile({ path: { file_id: id } });
		return result.data ?? null;
	}

	// Its own value, so an answer that changes only the progress does not start the polling again.
	const followed = $derived(
		running?.status === 'queued' || running?.status === 'running' ? running.id : null
	);
	// Follow the import until it ends; it carries on if the person leaves.
	$effect(() => {
		const id = followed;
		if (step !== 'adding' || !id) return;
		return pollProgress(
			() => readImport(id),
			(latest) => {
				if (latest) running = latest;
			}
		);
	});

	$effect(() => {
		if (step !== 'adding' || running?.status !== 'succeeded') return;
		// Files that were left out are listed here first.
		if (running.result?.files_refused) return;
		toast.success(
			addedText(running.result ?? { items_added: 0, items_deleted: 0, connections_added: 0 })
		);
		void goto(resolve('/items'));
	});

	/** Undoing an import can take away item types it made, so the picker is read again. */
	async function recheckTypes() {
		const types = await loadItemTypes().catch(() => null);
		if (types && itemType && !types.some((type) => type.slug === itemType)) itemType = null;
		pickerRound += 1;
	}

	/** After a failed import the file has gone, so it is chosen again from the start. */
	function tryAgain() {
		running = null;
		asked = false;
		fileId = null;
		bundleId = null;
		file = null;
		kind = null;
		startAgain();
		step = 'choose';
	}
</script>

<svelte:head>
	<title>Import items - Menagerist</title>
</svelte:head>

<Page width="form">
	<Card.Root>
		<Card.Header>
			<Card.Title class="font-heading text-xl">Import items</Card.Title>
			<Breadcrumb.Root>
				<Breadcrumb.List>
					{#each steps as name, index (name)}
						<Breadcrumb.Item>
							{#if index === stepIndex}
								<Breadcrumb.Page class="font-semibold">{name}</Breadcrumb.Page>
							{:else}
								<span>{name}</span>
							{/if}
						</Breadcrumb.Item>
						{#if index < steps.length - 1}
							<Breadcrumb.Separator />
						{/if}
					{/each}
				</Breadcrumb.List>
			</Breadcrumb.Root>
			<Card.Description>
				{#if step === 'choose'}
					{#if exported}
						A file exported from Menagerist brings its item types, fields and connections, and any
						pictures and files in it.
					{:else if undecided}
						A zip can be items exported from Menagerist, or a CSV together with the pictures and
						files its rows name.
					{:else if kind === 'csv_zip'}
						This zip has a CSV and its pictures. Choose the item type its rows become.
					{:else}
						A CSV, where each row becomes an item, or a file exported from Menagerist. To bring
						pictures too, zip them with the CSV and name each one in its row.
					{/if}
				{:else if step === 'match' && inspection}
					{rowsAndColumns(inspection)}. Read as {encodingName(inspection.encoding)}.
					{#if inspection.files === 0}
						The zip has no pictures or files beside the CSV.
					{:else if inspection.files != null}
						The zip has {filesText(inspection.files)}. A column can name them, such as
						<span class="font-mono">sleeve.jpg</span>.
					{:else if inspection.fetches_links}
						A column of web addresses can bring in the pictures and files they point to, fetched
						when the import runs.
					{/if}
				{/if}
			</Card.Description>
		</Card.Header>
		<Card.Content class="space-y-5">
			{#if step === 'choose'}
				<div class="space-y-2">
					<p class="text-sm font-medium">File</p>
					<FileDrop
						multiple={false}
						accept=".csv,text/csv,.zip,application/zip,.json,application/json"
						label={file?.name}
						disabled={loading}
						onFiles={chooseFile}
					/>
					{#if fileError}
						<p class="text-sm text-destructive" role="alert">{fileError}</p>
					{:else if loading && file && !fileId}
						<p class="text-sm text-muted-foreground" role="status">
							Uploading {file.name} ({formatSize(file.size)})…
						</p>
					{/if}
				</div>

				{#if !exported && !undecided}
					<div class="space-y-2">
						<p class="text-sm font-medium">Item type</p>
						{#key pickerRound}
							<TypePicker
								bind:value={itemType}
								allowClear={false}
								allowCreate={false}
								disabled={loading}
								onchange={startAgain}
							/>
						{/key}
						<p class="text-xs text-muted-foreground">
							The items are added under this type. Make the type first if it does not exist yet.
						</p>
						{#if typeNote}
							<p class="text-xs text-muted-foreground" role="status">{typeNote}</p>
						{/if}
					</div>

					<CollapsibleSection id="csv-import-options" title="More options" defaultOpen={false}>
						<div class="space-y-1.5">
							<label class="text-sm font-medium" for="csv-separator">List separator</label>
							<NativeSelect
								id="csv-separator"
								class="w-full sm:w-48 pointer-coarse:[&_select]:min-h-11"
								value={separator}
								onchange={(e) => (separator = e.currentTarget.value)}
							>
								{#each SEPARATORS as option (option.value)}
									<NativeSelectOption value={option.value}>{option.label}</NativeSelectOption>
								{/each}
							</NativeSelect>
							<p class="text-xs text-muted-foreground">
								Splits a cell that holds several values, such as tags.
							</p>
						</div>
					</CollapsibleSection>
				{/if}

				<div class="flex justify-end gap-2">
					<Button
						variant="outline"
						class="pointer-coarse:h-11"
						disabled={loading}
						href={resolve('/items')}
					>
						Cancel
					</Button>
					<Button
						class="pointer-coarse:h-11"
						disabled={!file || (!exported && !undecided && !itemType) || loading}
						onclick={readFile}
					>
						{loading ? 'Reading…' : 'Next'}
					</Button>
				</div>
			{:else if step === 'bundle' && bundleId}
				<BundleImport fileId={bundleId} onBack={() => (step = 'choose')} onGone={tryAgain} />
			{:else if step === 'match'}
				{#if fits.length > 0 || applied}
					<div class="space-y-1.5">
						<label class="text-sm font-medium" for="csv-saved-mapping">Saved mapping</label>
						<div class="flex flex-wrap items-center gap-2">
							<NativeSelect
								id="csv-saved-mapping"
								class="w-full sm:w-80 pointer-coarse:[&_select]:min-h-11"
								value={applied?.mapping.id ?? ''}
								onchange={(e) => chooseMapping(e.currentTarget.value)}
							>
								<NativeSelectOption value="">None: match the columns here</NativeSelectOption>
								{#each fits as fit (fit.mapping.id)}
									<NativeSelectOption value={fit.mapping.id}>
										{fit.mapping.name}{fit.fit === 'partial' ? ' (fits partly)' : ''}
									</NativeSelectOption>
								{/each}
							</NativeSelect>
							{#if applied}
								{const inUse = $derived(applied)}
								<Button
									variant="outline"
									size="sm"
									class="pointer-coarse:h-11"
									onclick={() => deleteMapping(inUse)}
								>
									Delete
								</Button>
							{/if}
						</div>
						{#if applied}
							<p class="text-xs text-muted-foreground" role="status">
								Using your “{applied.mapping.name}” mapping. Change any column below as usual.
							</p>
							{#each problems as problem (problem)}
								<p class="text-xs text-amber-700 dark:text-amber-400">{problem}</p>
							{/each}
						{:else}
							<p class="text-xs text-muted-foreground">
								{fits.some((f) => f.fit === 'full')
									? 'A mapping you saved fits this file.'
									: 'A mapping you saved fits this file partly.'}
							</p>
						{/if}
					</div>
				{/if}
				<div class="space-y-3">
					<div
						class="hidden gap-3 text-xs font-medium text-muted-foreground sm:grid sm:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_14rem]"
					>
						<span>Column</span>
						<span>First values</span>
						<span>Goes into</span>
					</div>
					<ul class="space-y-3">
						{#each choices as choice, index (choice.column)}
							<li
								class="grid gap-1.5 rounded-lg border p-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_14rem] sm:items-center sm:gap-3 sm:rounded-none sm:border-0 sm:border-b sm:p-0 sm:pb-3"
							>
								<label class="text-sm font-medium break-words" for={`csv-column-${index}`}>
									{choice.column}
								</label>
								<span class="text-sm break-words text-muted-foreground">
									{samples(choice.column)}
								</span>
								<NativeSelect
									id={`csv-column-${index}`}
									class="w-full pointer-coarse:[&_select]:min-h-11"
									value={targetOf(choice)}
									onchange={(e) => choose(choice.column, e.currentTarget.value)}
								>
									<NativeSelectOption value="">Don't import</NativeSelectOption>
									{#each options as option (option.value)}
										<NativeSelectOption
											value={option.value}
											disabled={option.disabled}
											title={option.hint}
										>
											{option.label}{option.note ? ` (${option.note})` : ''}
										</NativeSelectOption>
									{/each}
									<NativeSelectOption
										value={KEEP}
										disabled={!choice.extra && kept.length >= MAX_KEPT}
									>
										Keep as an extra detail
									</NativeSelectOption>
									<NativeSelectOption
										value={CONNECT}
										disabled={!choice.connect && connected >= MAX_CONNECTED}
									>
										Connect to an item by name
									</NativeSelectOption>
								</NativeSelect>
								{#if choice.connect}
									{const connect = $derived(choice.connect)}
									{const relationship = $derived(relationshipOf(connect.relationship_type))}
									<div class="grid gap-2 sm:col-span-3 sm:grid-cols-2 sm:pl-4">
										<div class="space-y-1">
											<label
												class="text-xs text-muted-foreground"
												for={`csv-connect-type-${index}`}
											>
												Connection type
											</label>
											<NativeSelect
												id={`csv-connect-type-${index}`}
												class="w-full pointer-coarse:[&_select]:min-h-11"
												value={connect.relationship_type ?? ''}
												disabled={!lookups.relationships}
												onchange={(e) =>
													(choices = connectColumn(choices, choice.column, {
														relationship_type: e.currentTarget.value || null
													}))}
											>
												<NativeSelectOption value="">
													{lookups.relationships ? 'Choose a connection type' : 'Loading…'}
												</NativeSelectOption>
												{#each inFamilyOrder(lookups.relationships ?? []) as option (option.slug)}
													<NativeSelectOption value={option.slug}>
														{familyLabel(option, lookups.relationships ?? [])}
													</NativeSelectOption>
												{/each}
											</NativeSelect>
											{#if lookups.relationshipsFailed}
												<p class="text-xs text-destructive" role="alert">
													Couldn't load your connection types.
													<button
														type="button"
														class="underline underline-offset-2"
														onclick={() => lookups.retryRelationships()}
													>
														Try again
													</button>
												</p>
											{/if}
										</div>
										<div class="space-y-1">
											<p class="text-xs text-muted-foreground">The other item's type</p>
											<TypePicker
												value={connect.item_type}
												allowClear={false}
												allowCreate={false}
												aria-label={`The other item's type for ${choice.column}`}
												onchange={(slug) =>
													(choices = connectColumn(choices, choice.column, { item_type: slug }))}
											/>
										</div>
										{#if relationship?.directional}
											<div class="space-y-1 sm:col-span-2">
												<label
													class="text-xs text-muted-foreground"
													for={`csv-connect-end-${index}`}
												>
													Which way
												</label>
												<NativeSelect
													id={`csv-connect-end-${index}`}
													class="w-full pointer-coarse:[&_select]:min-h-11"
													value={connect.row_end}
													onchange={(e) =>
														(choices = connectColumn(choices, choice.column, {
															row_end: e.currentTarget.value as ConnectionEnd
														}))}
												>
													{#each rowEndOptions(relationship) as option (option.value)}
														<NativeSelectOption value={option.value}>
															{option.label}
														</NativeSelectOption>
													{/each}
												</NativeSelect>
											</div>
										{/if}
										<div class="space-y-1 sm:col-span-2">
											<label
												class="text-xs text-muted-foreground"
												for={`csv-connect-missing-${index}`}
											>
												If you have no item with that name
											</label>
											<NativeSelect
												id={`csv-connect-missing-${index}`}
												class="w-full pointer-coarse:[&_select]:min-h-11"
												value={connect.on_missing}
												onchange={(e) =>
													(choices = connectColumn(choices, choice.column, {
														on_missing: e.currentTarget.value as NameLookup
													}))}
											>
												{#each MISSING as option (option.value)}
													<NativeSelectOption value={option.value}>
														{option.label}
													</NativeSelectOption>
												{/each}
											</NativeSelect>
										</div>
										<p class="text-xs text-muted-foreground sm:col-span-2">
											Each row connects to the item its cell names. Names are matched whatever their
											capitals and spacing, and each name is added once.
										</p>
									</div>
								{/if}
								{#if choice.extra}
									{const extra = $derived(choice.extra)}
									<div class="grid gap-2 sm:col-span-3 sm:grid-cols-[minmax(0,1fr)_14rem] sm:pl-4">
										<div class="space-y-1">
											<label class="text-xs text-muted-foreground" for={`csv-kept-name-${index}`}>
												Detail name
											</label>
											<SuggestInput
												id={`csv-kept-name-${index}`}
												value={extra.title}
												suggestions={nameSuggestions}
												oninput={(title) => nameKept(choice.column, title)}
											/>
										</div>
										<div class="space-y-1">
											<label class="text-xs text-muted-foreground" for={`csv-kept-kind-${index}`}>
												Kind
											</label>
											<NativeSelect
												id={`csv-kept-kind-${index}`}
												class="w-full pointer-coarse:[&_select]:min-h-11"
												value={extra.kind}
												onchange={(e) =>
													(choices = setKeptKind(
														choices,
														choice.column,
														e.currentTarget.value as ExtraFieldKind
													))}
											>
												{#each KEPT_KINDS as kind (kind)}
													<NativeSelectOption value={kind}>{kindLabel(kind)}</NativeSelectOption>
												{/each}
											</NativeSelect>
										</div>
										<p class="text-xs text-muted-foreground sm:col-span-2">
											{#if joined(extra.key)}
												{const field = $derived(joined(extra.key)!)}
												Joins the {field.label} detail already on {field.count === 1
													? '1 item'
													: `${field.count.toLocaleString('en-GB')} items`}.
											{/if}
											{extra.kind === 'choice'
												? 'Each item gets this detail for itself, with every different value in the column to choose from.'
												: 'Each item gets this detail for itself. Add it to the item type later to give every item the field.'}
										</p>
									</div>
								{/if}
							</li>
						{/each}
					</ul>
				</div>

				{#if keyChoices.length > 0}
					<div class="space-y-1.5">
						<label class="text-sm font-medium" for="csv-key">
							Recognise rows already imported by
						</label>
						<NativeSelect
							id="csv-key"
							class="w-full sm:w-80 pointer-coarse:[&_select]:min-h-11"
							value={activeKey ?? ''}
							onchange={(e) => (keyColumn = e.currentTarget.value || null)}
						>
							<NativeSelectOption value="">Nothing: add every row</NativeSelectOption>
							{#each keyChoices as column (column)}
								<NativeSelectOption value={column}>{column}</NativeSelectOption>
							{/each}
						</NativeSelect>
						<p class="text-xs text-muted-foreground">
							Pick a column that is different on every row, such as an ID. Importing the file again
							then adds only the new rows{inspection?.files ? ' and pictures' : ''}, and leaves out
							any you deleted.
						</p>
					</div>
				{/if}

				{#if inspection?.day_month_order}
					<div class="space-y-1.5">
						<label class="text-sm font-medium" for="csv-date-order">Dates like 03/04/2019</label>
						<NativeSelect
							id="csv-date-order"
							class="w-full sm:w-80 pointer-coarse:[&_select]:min-h-11"
							value={dateOrder}
							onchange={(e) => (dateOrder = e.currentTarget.value as DayMonthOrder)}
						>
							{#each DATE_ORDERS as option (option.value)}
								<NativeSelectOption value={option.value}>{option.label}</NativeSelectOption>
							{/each}
						</NativeSelect>
						<p class="text-xs text-muted-foreground">
							{inspection.day_month_order_certain
								? 'Chosen from the dates in the file.'
								: 'The dates do not settle this, so day first is a guess.'}
							Two-digit years from 00 to 49 are 2000 to 2049, and 50 to 99 are 1950 to 1999.
						</p>
					</div>
				{/if}

				{#if inspection?.fields.some((f) => f.kind === 'date' || f.kind === 'partialdate')}
					<p class="text-xs text-muted-foreground">
						Excel shows <span class="font-mono">Oct-18</span> for a full date it formatted as month and
						year, and saves it that way. To keep the day, set the column to dd/mm/yyyy before saving as
						CSV.
					</p>
				{/if}

				{#if !hasName(choices)}
					<p class="text-sm text-muted-foreground">Choose a column for Name.</p>
				{:else if !named}
					<p class="text-sm text-muted-foreground">Give each extra detail a name.</p>
				{:else if !ready}
					<p class="text-sm text-muted-foreground">
						Choose a connection type and the other item's type for each connected column.
					</p>
				{/if}

				<div class="flex justify-end gap-2">
					<Button variant="outline" class="pointer-coarse:h-11" onclick={() => (step = 'choose')}>
						Back
					</Button>
					<Button class="pointer-coarse:h-11" disabled={!ready} onclick={showPreview}>
						Preview
					</Button>
				</div>
			{:else if step === 'adding' && running}
				{#if running.status === 'failed'}
					<div class="space-y-1" role="alert">
						<p class="text-sm font-medium">The items couldn't be added</p>
						<p class="text-sm text-muted-foreground">{running.failure}</p>
					</div>
					<div class="flex justify-end">
						<Button class="pointer-coarse:h-11" onclick={tryAgain}>Choose a file</Button>
					</div>
				{:else if running.status === 'succeeded' && running.result?.files_refused}
					<ImportResult result={running.result} text={addedText(running.result)} />
				{:else}
					<ProgressPanel
						snapshot={running.status === 'running' ? (running.progress ?? null) : null}
						label="Adding the items"
						fallback={running.status === 'queued' ? waitingText(running.ahead) : 'Starting…'}
					/>
					<p class="text-sm text-muted-foreground">
						You can leave this page; the items are still added.
					</p>
				{/if}
			{:else}
				{#if kept.length > 0}
					<p class="text-sm text-muted-foreground">
						Each item also gets {kept.length === 1 ? 'an extra detail' : 'extra details'} of its own when
						its cell has a value: {kept
							.map((detail) => `${detail.title.trim()} (${kindLabel(detail.kind)})`)
							.join(', ')}.
					</p>
				{/if}
				{#if toCreate.length > 0}
					<p class="text-sm text-muted-foreground">
						New items from connected columns, with just their names: {toCreate
							.slice(0, LISTED)
							.join(', ')}{toCreate.length > LISTED
							? ` and ${(toCreate.length - LISTED).toLocaleString('en-GB')} more`
							: ''}.
					</p>
				{/if}
				{#if activeKey !== null}
					<div class="flex items-start gap-2 pointer-coarse:min-h-11">
						<Checkbox
							id="csv-whole-source"
							checked={wholeSource}
							disabled={loading}
							onCheckedChange={(on) => {
								wholeSource = on === true;
								if (!wholeSource) deleteMissing = [];
								void planAgain();
							}}
							class="mt-0.5"
						/>
						<label for="csv-whole-source" class="flex flex-col text-sm">
							This file is everything in the source
							<span class="text-xs text-muted-foreground">
								Items you imported before that it no longer has are listed, and you choose which to
								delete.
							</span>
						</label>
					</div>
				{/if}
				{#if deleted.length > 0}
					<section class="space-y-2" aria-label="Deleted after importing">
						<h3 class="text-sm font-medium">Deleted after importing</h3>
						<p class="text-xs text-muted-foreground">
							You deleted {deleted.length === 1 ? 'this' : 'these'} after an earlier import, so
							{deleted.length === 1 ? 'it is' : 'they are'} left out. Tick one to bring it back.
						</p>
						<ul class="space-y-1.5">
							{#each deleted.slice(0, DELETED_SHOWN) as row, index (row.key)}
								<li class="flex items-center gap-2 text-sm">
									<Checkbox
										id={`csv-restore-${index}`}
										checked={row.restored}
										disabled={loading}
										onCheckedChange={(on) => bringBack(row.key, on === true)}
									/>
									<label for={`csv-restore-${index}`}>{row.label}</label>
								</li>
							{/each}
							{#if deleted.length > DELETED_SHOWN}
								<li class="text-sm text-muted-foreground">
									and {(deleted.length - DELETED_SHOWN).toLocaleString('en-GB')} more
								</li>
							{/if}
						</ul>
						{#if deleted.some((row) => !row.restored)}
							<Button
								variant="outline"
								size="sm"
								class="pointer-coarse:h-11"
								disabled={loading}
								onclick={bringAllBack}
							>
								Bring them all back
							</Button>
						{/if}
					</section>
				{/if}
				{#if namesakes.length > 0}
					{const kept = $derived(namesakes.filter((row) => !row.leftOut))}
					<section class="space-y-2" aria-label="Names you already have">
						<h3 class="text-sm font-medium">Names you already have</h3>
						<p class="text-xs text-muted-foreground">
							{namesakes.length === 1 ? 'This row has' : 'These rows have'} the name of an item of this
							type you have. {namesakes.length === 1 ? 'It is' : 'They are'} added unless you leave
							{namesakes.length === 1 ? 'it' : 'them'} out.
						</p>
						<ul class="space-y-1.5">
							{#each namesakes.slice(0, DELETED_SHOWN) as row, index (row.ref)}
								<li class="flex items-start gap-2 text-sm">
									<Checkbox
										id={`csv-leave-out-${index}`}
										checked={row.leftOut}
										disabled={loading}
										onCheckedChange={(on) => leaveRowsOut([row.ref], on === true)}
										class="mt-0.5"
									/>
									<div class="flex min-w-0 flex-col">
										<label for={`csv-leave-out-${index}`}>Leave out {row.label}</label>
										{#if row.namesakeId}
											<span class="text-xs break-words text-muted-foreground">
												You already have an item called
												<a
													href={resolve('/items/[id]', { id: row.namesakeId })}
													target="_blank"
													rel="noopener"
													class="underline underline-offset-2 hover:text-foreground"
												>
													{row.namesakeName}<span class="sr-only"> (opens in a new tab)</span>
												</a>.
											</span>
										{/if}
									</div>
								</li>
							{/each}
							{#if namesakes.length > DELETED_SHOWN}
								<li class="text-sm text-muted-foreground">
									and {(namesakes.length - DELETED_SHOWN).toLocaleString('en-GB')} more
								</li>
							{/if}
						</ul>
						{#if namesakes.length > 1}
							<Button
								variant="outline"
								size="sm"
								class="pointer-coarse:h-11"
								disabled={loading}
								onclick={() =>
									leaveRowsOut(
										namesakes.map((row) => row.ref),
										kept.length > 0
									)}
							>
								{kept.length > 0 ? `Leave all ${namesakes.length} out` : 'Add them all'}
							</Button>
						{/if}
					</section>
				{/if}
				{#if plan?.pictures}
					<ImportPictures pictures={plan.pictures} again={recognised} />
				{/if}
				<section class="space-y-2" aria-label="Save this mapping">
					{#if saveOpen}
						<form class="flex flex-wrap items-end gap-2" onsubmit={saveMapping}>
							<div class="w-full space-y-1 sm:w-80">
								<label class="text-sm font-medium" for="csv-mapping-name">Mapping name</label>
								<Input
									id="csv-mapping-name"
									bind:value={saveName}
									maxlength={100}
									placeholder="Such as Discogs export"
									class="pointer-coarse:h-11"
								/>
							</div>
							<Button
								type="submit"
								class="pointer-coarse:h-11"
								disabled={!tidyName(saveName) || savingMapping}
							>
								{replacing ? 'Replace' : 'Save'}
							</Button>
							<Button
								type="button"
								variant="ghost"
								class="pointer-coarse:h-11"
								onclick={() => (saveOpen = false)}
							>
								Cancel
							</Button>
						</form>
						{#if replacing}
							<p class="text-xs text-muted-foreground">
								You already have “{replacing.name}” for this item type. Saving replaces it.
							</p>
						{:else}
							<p class="text-xs text-muted-foreground">
								Keeps where each column goes, how the file is read and the column that recognises
								rows, for files like this one.
							</p>
						{/if}
						{#if saveError}
							<p class="text-sm text-destructive" role="alert">{saveError}</p>
						{/if}
					{:else}
						<Button variant="outline" size="sm" class="pointer-coarse:h-11" onclick={openSave}>
							Save this mapping…
						</Button>
					{/if}
				</section>
				<PlanPreview
					plan={shown}
					{loading}
					{busy}
					error={planError}
					fieldTitles={titles}
					alsoAdds={recognised && (plan?.pictures?.files ?? 0) > 0}
					confirmLabel={plan ? importText(plan) : 'Add'}
					onChooseDelete={wholeSource ? chooseDelete : undefined}
					cancelLabel="Back"
					onCancel={() => (step = 'match')}
					onConfirm={addItems}
				/>
			{/if}
		</Card.Content>
	</Card.Root>
	{#if step === 'choose'}
		<EarlierImports onUndone={recheckTypes} />
	{/if}
</Page>
