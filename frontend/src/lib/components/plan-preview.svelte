<script lang="ts">
	import type { PlannedEntityResponse } from '$lib/api/client';
	import {
		LISTED,
		madeLine,
		summarisePlan,
		type ImportPlan,
		type PlanGroup
	} from '$lib/import-plan';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';

	let {
		plan,
		loading = false,
		error = null,
		busy = false,
		alsoAdds = false,
		confirmLabel = 'Add',
		busyLabel = 'Adding…',
		cancelLabel = 'Cancel',
		fieldTitles = {},
		onChooseDelete,
		onCancel,
		onConfirm
	}: {
		/** What going ahead would do; null while it is being worked out. */
		plan: ImportPlan | null;
		loading?: boolean;
		/** Why the preview could not be worked out. */
		error?: string | null;
		busy?: boolean;
		/** Whether there is more to add than the plan lists, such as pictures for items you have. */
		alsoAdds?: boolean;
		confirmLabel?: string;
		busyLabel?: string;
		cancelLabel?: string;
		/** What people call each field a recognised row lists as changed, by its plan key. */
		fieldTitles?: Record<string, string>;
		/** Given when items the source no longer holds can be chosen for deleting, by key. */
		onChooseDelete?: (keys: string[], on: boolean) => void;
		onCancel: () => void;
		onConfirm: () => void;
	} = $props();

	const summary = $derived(plan ? summarisePlan(plan) : null);
	const made = $derived(plan ? madeLine(plan) : null);
	const stuck = $derived(
		summary !== null && (summary.blockers.length > 0 || summary.conflicts.length > 0)
	);
	const updatingShown = $derived(summary ? summary.updating.slice(0, LISTED) : []);
	const haveShown = $derived(summary ? summary.have.slice(0, LISTED) : []);
	const missingShown = $derived(summary ? summary.missing.slice(0, LISTED) : []);
	const allKeys = $derived(
		summary ? summary.missing.flatMap((e) => (e.source_key ? [e.source_key] : [])) : []
	);
	const skippedShown = $derived(summary ? summary.skipped.slice(0, LISTED) : []);

	/** Why it is left as you have it: the reason, what it is called now and what changed. */
	function note(entity: PlannedEntityResponse): string {
		const parts = entity.reason ? [entity.reason] : [];
		if (entity.matched_name && entity.matched_name !== entity.label) {
			parts.push(`Yours is called ${entity.matched_name}`);
		}
		const title = (key: string) => fieldTitles[key] ?? key;
		if (entity.changed.length > 0) {
			parts.push(`Takes from the file: ${entity.changed.map(title).join(', ')}`);
		}
		if (entity.kept.length > 0) {
			parts.push(`Keeps your ${entity.kept.map(title).join(', ')}`);
		}
		return parts.map((part) => ` · ${part}`).join('');
	}

	function detail(group: PlanGroup): string {
		if (group.names.length === 0) return '';
		const more = group.more > 0 ? ` and ${group.more} more` : '';
		return `: ${group.names.join(', ')}${more}`;
	}
</script>

<div class="space-y-4">
	{#if loading}
		<p class="py-4 text-center text-sm text-muted-foreground">Checking what this will add…</p>
	{:else if error}
		<p class="text-sm text-destructive" role="alert">{error}</p>
	{:else if summary}
		{#if made}
			<p class="text-sm text-muted-foreground">{made}</p>
		{/if}
		{#if plan?.made_by_newer_version}
			<p class="text-sm text-amber-700 dark:text-amber-400" role="status">
				This file is from a newer version of Menagerist than this one, so it may hold things this
				version does not understand.
			</p>
		{/if}
		{#if stuck}
			<section class="space-y-1" aria-label="What stops this">
				<h3 class="text-sm font-medium">This can't go ahead</h3>
				<ul class="space-y-1 text-sm text-destructive" role="alert">
					{#each summary.blockers as blocker (blocker.code + blocker.reason)}
						<li>{blocker.reason}</li>
					{/each}
					{#each summary.conflicts as conflict (conflict.kind + conflict.ref)}
						<li>{conflict.reason ?? conflict.label}</li>
					{/each}
				</ul>
			</section>
		{/if}
		{#if summary.adding.length > 0}
			<section class="space-y-1" aria-label="What will be added">
				<h3 class="text-sm font-medium">Will be added</h3>
				<ul class="space-y-1 text-sm">
					{#each summary.adding as group (group.kind)}
						<li>
							<span class="font-medium">{group.heading}</span><span class="text-muted-foreground">
								{detail(group)}
							</span>
						</li>
					{/each}
				</ul>
			</section>
		{:else if !stuck && !alsoAdds && summary.updating.length === 0}
			<p class="text-sm text-muted-foreground">You already have everything here.</p>
		{/if}
		{#if summary.updating.length > 0}
			<section class="space-y-1" aria-label="What will be updated">
				<h3 class="text-sm font-medium">Will be updated</h3>
				<ul class="space-y-1 text-sm">
					{#each updatingShown as entity (entity.kind + entity.ref)}
						<li>
							{entity.label}<span class="text-muted-foreground">{note(entity)}</span>
						</li>
					{/each}
					{#if summary.updating.length > updatingShown.length}
						<li class="text-muted-foreground">
							and {summary.updating.length - updatingShown.length} more
						</li>
					{/if}
				</ul>
			</section>
		{/if}
		{#if summary.have.length > 0}
			<section class="space-y-1" aria-label="What you already have">
				<h3 class="text-sm font-medium">You already have</h3>
				<ul class="space-y-1 text-sm text-muted-foreground">
					{#each haveShown as entity (entity.kind + entity.ref)}
						<li>{entity.label}{note(entity)}</li>
					{/each}
					{#if summary.have.length > haveShown.length}
						<li>and {summary.have.length - haveShown.length} more</li>
					{/if}
				</ul>
			</section>
		{/if}
		{#if summary.missing.length > 0}
			<section class="space-y-1" aria-label="No longer in the file">
				<h3 class="text-sm font-medium">No longer in the file</h3>
				<p class="text-xs text-muted-foreground">
					You imported {summary.missing.length === 1 ? 'this' : 'these'} before.
					{#if onChooseDelete}
						They are kept unless you tick them. Ticked ones go to Recently deleted, where they can
						be restored, along with their connections.
					{:else}
						They are kept as they are.
					{/if}
				</p>
				<ul class="space-y-1 text-sm text-muted-foreground">
					{#each missingShown as entity, index (entity.kind + entity.ref)}
						<li class="flex items-center gap-2 pointer-coarse:min-h-11">
							{#if onChooseDelete && entity.source_key}
								<Checkbox
									id={`plan-delete-${index}`}
									checked={entity.action === 'delete'}
									onCheckedChange={(on) => onChooseDelete([entity.source_key!], on === true)}
								/>
								<label for={`plan-delete-${index}`}>{entity.label}</label>
							{:else}
								{entity.label}
							{/if}
						</li>
					{/each}
					{#if summary.missing.length > missingShown.length}
						<li>and {summary.missing.length - missingShown.length} more</li>
					{/if}
				</ul>
				{#if onChooseDelete}
					<div class="flex flex-wrap gap-2 pt-1">
						<Button
							type="button"
							variant="outline"
							size="sm"
							class="pointer-coarse:h-11"
							onclick={() => onChooseDelete(allKeys, true)}
						>
							Tick all {summary.missing.length}
						</Button>
						{#if summary.missing.some((e) => e.action === 'delete')}
							<Button
								type="button"
								variant="ghost"
								size="sm"
								class="pointer-coarse:h-11"
								onclick={() => onChooseDelete(allKeys, false)}
							>
								Untick all
							</Button>
						{/if}
					</div>
				{/if}
			</section>
		{/if}
		{#if summary.skipped.length > 0}
			<section class="space-y-1" aria-label="What is left out">
				<h3 class="text-sm font-medium">Left out</h3>
				<ul class="space-y-1 text-sm text-muted-foreground">
					{#each skippedShown as entity (entity.kind + entity.ref)}
						<li>{entity.label}{entity.reason ? ` · ${entity.reason}` : ''}</li>
					{/each}
					{#if summary.skipped.length > skippedShown.length}
						<li>and {summary.skipped.length - skippedShown.length} more</li>
					{/if}
				</ul>
			</section>
		{/if}
	{/if}
	<div class="flex justify-end gap-2">
		<Button
			type="button"
			variant="outline"
			class="pointer-coarse:h-11"
			disabled={busy}
			onclick={onCancel}
		>
			{cancelLabel}
		</Button>
		{#if summary?.canAdd || (alsoAdds && plan?.ready)}
			<Button type="button" class="pointer-coarse:h-11" disabled={busy} onclick={onConfirm}>
				{busy ? busyLabel : confirmLabel}
			</Button>
		{/if}
	</div>
</div>
