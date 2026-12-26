<script lang="ts">
	import { changesSources, enrichmentSources } from '$lib/enrichment-sources.svelte';
	import Page from '$lib/components/page.svelte';
	import { resolve } from '$app/paths';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { tick, untrack } from 'svelte';
	import { toast } from 'svelte-sonner';
	import {
		Check,
		ChevronDown,
		Pencil,
		Info,
		Server,
		RefreshCw,
		RotateCcw,
		X
	} from '@lucide/svelte';
	import {
		getSettingsSchema,
		listInstanceSettings,
		updateInstanceSettings,
		resetInstanceSetting,
		type SettingResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { auth } from '$lib/auth.svelte.js';
	import { delayedLoading } from '$lib/delayed-loading.svelte.js';
	import { coreForProp } from '$lib/field-types';
	import { optionLabel } from '$lib/field-types/choice/stale-choice';
	import { readPropMeta } from '$lib/schema-meta';
	import type { JsonSchemaProperty } from '$lib/schema-types';
	import {
		coerce,
		formProp,
		groupOfSetting,
		groupSettings,
		isChanged,
		lockedNote,
		pickSection,
		restartNote,
		schemaProperties,
		settingId,
		settingKeyFromHash,
		sourceLabel,
		staleNote,
		updateBody,
		type SettingValue
	} from '$lib/settings-form';
	import SettingsHistory from '$lib/components/settings-history.svelte';
	import BackButton from '$lib/components/back-button.svelte';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import IconButton from '$lib/components/icon-button.svelte';
	import SourceCacheClear from '$lib/components/source-cache-clear.svelte';
	import * as Collapsible from '$lib/components/ui/collapsible/index.js';
	import { panelOpen, sourcePanel } from '$lib/source-settings';
	import { providerOfGroup } from '$lib/source-cache';
	import SettingsSectionNav, { type Section } from '$lib/components/settings-section-nav.svelte';
	import { Skeleton } from '$lib/components/ui/skeleton/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import { desktop } from '$lib/viewport.svelte';

	const canRead = $derived(auth.can('settings:instance:read'));
	const canWrite = $derived(auth.can('settings:instance:write'));
	const canClearCache = $derived(auth.can('enrichment:cache:clear'));

	let items = $state.raw<SettingResponse[]>([]);
	let schema = $state.raw<unknown>(null);
	let drafts = $state<Record<string, unknown>>({});
	let fieldErrors = $state<Record<string, string>>({});
	let loading = $state(true);
	let error = $state<string | null>(null);
	let saving = $state<string | null>(null);
	// A source's panel the person opened or shut by hand; until then it is open when the source is on.
	let opened = $state<Record<string, boolean>>({});

	const groups = $derived(groupSettings(items));
	// One section shows at a time. `?section=` names it; a `#setting-<key>` link also picks the
	// section holding that setting, so a link to one setting needs nothing else.
	const linkedKey = $derived(settingKeyFromHash(page.url.hash));
	const activeKey = $derived(
		pickSection(groups, page.url.searchParams.get('section'), groupOfSetting(items, linkedKey))
	);
	const activeGroup = $derived(groups.find((g) => g.group === activeKey));
	const sections = $derived<Section[]>(
		groups.map((g) => ({
			key: g.group,
			label: g.label,
			count: g.items.length,
			href: `${resolve('/settings/server')}?section=${encodeURIComponent(g.group)}`
		}))
	);
	let highlighted = $state<string | null>(null);
	const props = $derived(schemaProperties(schema));
	const loadingDisplay = delayedLoading();
	$effect(() => loadingDisplay.set(loading));
	$effect(() => {
		if (canRead) untrack(() => void load());
		else loading = false;
	});

	async function focusHeading(key: string) {
		await tick();
		document.getElementById(settingId(key))?.focus();
	}
	function openSection(section: Section) {
		void goto(section.href, { noScroll: true, keepFocus: true });
	}
	// Brings a linked setting into view and marks it for a moment once the page has loaded.
	$effect(() => {
		const key = linkedKey;
		if (loading || key === null || !items.some((item) => item.key === key)) return;
		let timer: ReturnType<typeof setTimeout>;
		void tick().then(() => {
			const heading = document.getElementById(settingId(key));
			if (!heading) return;
			heading.scrollIntoView({ block: 'center' });
			heading.focus({ preventScroll: true });
			highlighted = key;
			timer = setTimeout(() => (highlighted = null), 2500);
		});
		return () => clearTimeout(timer);
	});
	function widgetFor(item: SettingResponse) {
		const schemaProperty = props[item.key];
		if (schemaProperty === undefined) return null;
		const prop = formProp(schemaProperty);
		const core = coreForProp(prop);
		return core ? { prop, core } : null;
	}
	function changed(item: SettingResponse) {
		const widget = widgetFor(item);
		return widget !== null && isChanged(widget.prop, item.value as SettingValue, drafts[item.key]);
	}
	function plainText(value: unknown, prop: JsonSchemaProperty | undefined) {
		if (Array.isArray(value)) return value.join(', ');
		const text = String(value ?? '');
		return prop ? optionLabel(readPropMeta(prop).labels, text) : text;
	}
	function setDraft(key: string, value: unknown) {
		drafts[key] = value;
		delete fieldErrors[key];
	}
	function replaceItems(updated: SettingResponse[]) {
		items = items.map((item) => updated.find((u) => u.key === item.key) ?? item);
		for (const item of updated) {
			drafts[item.key] = item.value;
			delete fieldErrors[item.key];
		}
	}

	async function load(quiet = false) {
		if (!quiet) loading = true;
		error = null;
		try {
			const [schemaResult, listResult] = await Promise.all([
				getSettingsSchema(),
				listInstanceSettings()
			]);
			if (schemaResult.error || !listResult.data) {
				error = networkAwareError(listResult.error ? listResult : schemaResult).title;
			} else {
				schema = schemaResult.data;
				// A quiet reload keeps edits the person made, unless the setting is now locked.
				const kept = quiet ? new Set(items.filter(changed).map((item) => item.key)) : new Set();
				items = listResult.data;
				drafts = Object.fromEntries(
					items.map((item) => [
						item.key,
						kept.has(item.key) && !item.locked ? drafts[item.key] : item.value
					])
				);
				fieldErrors = {};
			}
		} catch {
			error = 'Could not load settings. Check your connection and try again.';
		} finally {
			loading = false;
		}
	}

	type Outcome = { ok: true; item: SettingResponse } | { ok: false };

	// Shows its own failure (a toast, or the field message for a rejected value) and reports back.
	async function send(
		key: string,
		call: () => Promise<{
			data?: SettingResponse | SettingResponse[];
			error?: unknown;
			response?: Response | null;
		}>,
		showRejection: (message: string) => void
	): Promise<Outcome> {
		saving = key;
		try {
			const result = await call();
			const status = result.response?.status;
			const updated = Array.isArray(result.data) ? result.data : result.data && [result.data];
			const item = updated?.find((u) => u.key === key);
			if (!result.error && updated && item) {
				replaceItems(updated);
				// The sidebar and the Sources page follow a source turned on or off without a reload.
				if (changesSources(key)) void enrichmentSources.load(true);
				return { ok: true, item };
			}
			if (status === 400) showRejection(errorMessage(result.error));
			else if (status === 409) {
				toast.error('This setting is now set by your deployment.');
				await load(true);
			} else {
				const failure = networkAwareError(result);
				toast.error(failure.title, { description: failure.description });
			}
		} catch {
			toast.error('Could not save. Check your connection and try again.');
		} finally {
			saving = null;
		}
		return { ok: false };
	}

	// Puts a setting back to what it was before a change.
	async function restore(previous: SettingResponse) {
		const key = previous.key;
		const outcome = await send(
			key,
			() =>
				previous.source === 'default'
					? resetInstanceSetting({ path: { key } })
					: updateInstanceSettings({ body: updateBody(key, previous.value as SettingValue) }),
			(message) => toast.error(message)
		);
		if (outcome.ok) toast('Change undone');
		await focusHeading(key);
	}

	async function save(item: SettingResponse) {
		const widget = widgetFor(item);
		if (!widget || saving || !canWrite) return;
		const coerced = coerce(widget.prop, drafts[item.key]);
		if (!coerced.ok) {
			fieldErrors[item.key] = coerced.message;
			return;
		}
		delete fieldErrors[item.key];
		const outcome = await send(
			item.key,
			() => updateInstanceSettings({ body: updateBody(item.key, coerced.value) }),
			(message) => (fieldErrors[item.key] = message)
		);
		if (outcome.ok) {
			toast.success('Saved', {
				action: { label: 'Undo', onClick: () => void restore(item) },
				duration: 5000
			});
			await focusHeading(item.key);
		}
	}

	async function discard(item: SettingResponse) {
		drafts[item.key] = item.value;
		delete fieldErrors[item.key];
		await focusHeading(item.key);
	}

	async function reset(item: SettingResponse) {
		if (saving || !canWrite) return;
		const key = item.key;
		const outcome = await send(
			key,
			() => resetInstanceSetting({ path: { key } }),
			(message) => toast.error(message)
		);
		if (outcome.ok) {
			toast('Reset to default', {
				action: {
					label: 'Undo',
					onClick: () => void restore({ ...item, source: 'instance' })
				},
				duration: 5000
			});
			await focusHeading(key);
		}
	}
</script>

<svelte:head><title>Settings - Menagerist</title></svelte:head>

{#snippet origin(item: SettingResponse)}
	<Badge variant="secondary">
		{#if item.source === 'env'}
			<Server aria-hidden="true" />
		{:else if item.source === 'default'}
			<Info aria-hidden="true" />
		{:else}
			<Pencil aria-hidden="true" />
		{/if}
		{sourceLabel(item)}
	</Badge>
{/snippet}

{#snippet controls(item: SettingResponse, inline = false)}
	{const widget = $derived(widgetFor(item))}
	{const editable = $derived(canWrite && !item.locked && widget !== null)}
	{const isSaving = $derived(saving === item.key)}
	<div class={inline ? 'flex flex-wrap items-center gap-2' : 'space-y-2'}>
		{#if editable && widget}
			{const Input = $derived(widget.core.InputWidget)}
			<div class={isSaving ? 'opacity-60' : undefined}>
				<Input
					value={drafts[item.key]}
					onChange={(value) => setDraft(item.key, value)}
					ariaLabel={item.title}
					prop={widget.prop}
				/>
			</div>
		{:else if widget?.prop.type === 'boolean'}
			<!-- Looks like the switch it becomes when it can be changed. -->
			{const on = $derived(item.value === true)}
			<button
				type="button"
				role="switch"
				disabled
				aria-checked={on}
				aria-label={item.title}
				class="inline-flex h-6 w-11 shrink-0 items-center rounded-full border border-transparent opacity-60 {on
					? 'bg-primary'
					: 'bg-input'}"
			>
				<span
					class="pointer-events-none block size-5 rounded-full bg-background shadow {on
						? 'translate-x-5'
						: 'translate-x-0'}"
				></span>
			</button>
		{:else if widget?.core.ViewWidget}
			{const View = $derived(widget.core.ViewWidget)}
			<View value={item.value} prop={widget.prop} />
		{:else}
			<p class="text-sm">{plainText(item.value, widget?.prop)}</p>
		{/if}

		{#if fieldErrors[item.key]}
			<p role="alert" class="text-sm text-destructive">{fieldErrors[item.key]}</p>
		{/if}

		{#if editable && (changed(item) || item.source === 'instance')}
			<div class="flex flex-wrap items-center gap-2">
				{#if changed(item)}
					<Button class="pointer-coarse:h-11" disabled={isSaving} onclick={() => save(item)}>
						{#if isSaving}<Spinner
								class="motion-reduce:animate-none"
								aria-hidden="true"
							/>{:else}<Check class="size-4" aria-hidden="true" />{/if}
						{isSaving ? 'Saving...' : 'Save'}
					</Button>
					<IconButton label="Discard" disabled={isSaving} onclick={() => discard(item)}>
						<X />
					</IconButton>
				{/if}
				{#if item.source === 'instance'}
					<IconButton label="Reset to default" disabled={isSaving} onclick={() => reset(item)}>
						<RotateCcw />
					</IconButton>
				{/if}
			</div>
		{/if}
	</div>
{/snippet}

{#snippet row(item: SettingResponse)}
	{const locked = $derived(lockedNote(item))}
	{const restart = $derived(restartNote(item))}
	{const stale = $derived(staleNote(item))}
	<li
		class="grid grid-cols-1 gap-x-8 gap-y-2 px-4 py-3 transition-colors duration-700 motion-reduce:transition-none lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)] {highlighted ===
		item.key
			? 'bg-accent'
			: ''}"
	>
		<div class="space-y-1">
			<div class="flex flex-wrap items-center gap-2">
				<svelte:element
					this={(activeGroup?.parts.length ?? 0) > 1 ? 'h4' : 'h3'}
					id={settingId(item.key)}
					tabindex="-1"
					class="font-heading font-semibold outline-none focus-visible:underline"
				>
					{item.title}
				</svelte:element>
				{@render origin(item)}
			</div>
			{#if item.description}
				<!-- A description may hold a web address longer than a phone is wide. -->
				<p class="text-sm [overflow-wrap:anywhere] text-muted-foreground">{item.description}</p>
			{/if}
			{#if locked}<p class="text-sm text-muted-foreground">{locked}</p>{/if}
			{#if restart}<p class="text-sm text-muted-foreground">{restart}</p>{/if}
			{#if stale}<p class="text-sm text-muted-foreground">{stale}</p>{/if}
		</div>

		{@render controls(item)}
	</li>
{/snippet}

<Page width="reading">
	<BackButton peer fallback={resolve('/admin')} />
	<div>
		<h1 class="font-heading text-3xl font-semibold tracking-tight">Settings</h1>
		<p class="mt-1 text-muted-foreground">Change how this Menagerist runs.</p>
	</div>

	{#if !canRead}
		<Alert.Root>
			<Alert.Description>Only administrators can change settings.</Alert.Description>
		</Alert.Root>
	{:else}
		{#if error}
			<Alert.Root variant="destructive">
				<Alert.Description>{error}</Alert.Description>
				<Button
					variant="outline"
					class="mt-2 pointer-coarse:h-11"
					disabled={loading}
					onclick={() => load()}
				>
					<RefreshCw class="size-4" aria-hidden="true" />Retry
				</Button>
			</Alert.Root>
		{/if}
		{#if loadingDisplay.show}
			<div role="status" aria-label="Loading settings" class="space-y-3">
				<Skeleton class="h-40 w-full" /><Skeleton class="h-40 w-full" />
			</div>
		{:else if !loading && !error && items.length === 0}
			<p class="rounded-xl border p-6 text-muted-foreground">
				There are no settings to change yet.
			</p>
		{/if}

		{#if activeGroup}
			<div class="grid gap-4 lg:grid-cols-[12rem_minmax(0,1fr)] lg:gap-8">
				<div class="lg:sticky lg:top-4 lg:self-start">
					<SettingsSectionNav
						{sections}
						active={activeKey}
						variant={desktop.current ? 'list' : 'select'}
						onselect={openSection}
					/>
				</div>
				<section class="flex min-w-0 flex-col gap-2" aria-labelledby="settings-section-heading">
					<h2 id="settings-section-heading" class="font-heading text-lg font-semibold">
						{activeGroup.label}
					</h2>
					{#each activeGroup.parts as part (part.group)}
						{const several = $derived(activeGroup.parts.length > 1)}
						{const panel = $derived(several ? sourcePanel(part.group, part.items) : null)}
						{#if panel}
							{const holdsLinked = $derived(
								part.items.some((item) => item.key === linkedKey && item !== panel.enabled)
							)}
							{const isOpen = $derived(panelOpen(opened[part.group], panel.on, holdsLinked))}
							<Collapsible.Root
								open={isOpen}
								onOpenChange={(value) => (opened[part.group] = value)}
								class="rounded-xl border bg-card"
								role="group"
								aria-label={part.label}
							>
								<div class="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
									<h3 class="min-w-0 flex-1 basis-40 font-heading text-base font-semibold">
										<Collapsible.Trigger
											id={settingId(panel.enabled.key)}
											class="flex items-center gap-2 rounded-md text-left focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none pointer-coarse:min-h-11"
										>
											<ChevronDown
												class="size-4 shrink-0 transition-transform motion-reduce:transition-none {isOpen
													? ''
													: '-rotate-90'}"
												aria-hidden="true"
											/>
											{part.label}
											<Badge variant={panel.on ? 'default' : 'secondary'}>
												{panel.on ? 'On' : 'Off'}
											</Badge>
										</Collapsible.Trigger>
									</h3>
									<div class="flex flex-wrap items-center gap-2">
										{@render origin(panel.enabled)}
										{@render controls(panel.enabled, true)}
									</div>
									{#each [lockedNote(panel.enabled), restartNote(panel.enabled), staleNote(panel.enabled)] as note, at (at)}
										{#if note}<p class="basis-full text-sm text-muted-foreground">{note}</p>{/if}
									{/each}
								</div>
								<Collapsible.Content>
									<ul class="divide-y border-t" aria-busy={loading}>
										{#each panel.rest as item (item.key)}
											{@render row(item)}
										{/each}
									</ul>
									{#if canClearCache}
										<div class="border-t px-4 py-3">
											<SourceCacheClear provider={providerOfGroup(part.group)} label={part.label} />
										</div>
									{/if}
								</Collapsible.Content>
							</Collapsible.Root>
						{:else}
							<div
								class="flex flex-col gap-2"
								role={several ? 'group' : undefined}
								aria-label={several ? part.label : undefined}
							>
								<!-- A section that gathers several groups names each one above its settings. -->
								{#if several}
									<h3 class="mt-2 font-heading text-base font-semibold">{part.label}</h3>
								{/if}
								<ul class="divide-y rounded-xl border bg-card" aria-busy={loading}>
									{#each part.items as item (item.key)}
										{@render row(item)}
									{/each}
								</ul>
								{#if canClearCache && providerOfGroup(part.group)}
									<SourceCacheClear provider={providerOfGroup(part.group)} label={part.label} />
								{/if}
							</div>
						{/if}
					{/each}
					{#if canClearCache && activeGroup.parts.filter( (part) => providerOfGroup(part.group) ).length > 1}
						<SourceCacheClear />
					{/if}
				</section>
			</div>
		{/if}
	{/if}
	{#if canRead}
		<SettingsHistory
			kind="instance"
			refreshKey={items}
			title={(key) => items.find((item) => item.key === key)?.title ?? key}
		/>
	{/if}
</Page>
