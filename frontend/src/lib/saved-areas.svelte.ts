import {
	createArea,
	deleteArea,
	getArea,
	listAreas,
	lookUpAreas,
	renameArea,
	type AreaDetailResponse,
	type AreaResponse,
	type AreaSummaryResponse
} from '$lib/api/client';

const FAILED = 'The area lookup did not answer. Try again shortly.';
const NOT_SAVED = 'That area could not be saved.';
const NOT_RENAMED = 'That area could not be renamed.';
const MAX_NAME = 200;

const told = (error: unknown, otherwise: string) =>
	(error as { detail?: string } | undefined)?.detail ?? otherwise;

/** The person's saved areas, and finding new ones by name. */
class SavedAreas {
	/** Null until read. */
	areas = $state<AreaSummaryResponse[] | null>(null);
	#loading: Promise<void> | null = null;
	// Only an area's name can change, so an outline is read once, until renamed.
	#outlines = new Map<string, Promise<AreaDetailResponse | null>>();

	/** Read the areas, once. A failed read is tried again the next time. */
	load(): Promise<void> {
		this.#loading ??= listAreas()
			.then((result) => {
				if (result.data) this.areas = result.data;
				else this.#loading = null;
			})
			.catch(() => {
				this.#loading = null;
			});
		return this.#loading;
	}

	/** An area's name: null when it is gone, undefined until known. */
	nameOf(id: string): string | null | undefined {
		void this.load();
		if (this.areas === null) return undefined;
		return this.areas.find((area) => area.id === id)?.name ?? null;
	}

	/** An area with its outline, or null when it cannot be had. */
	outline(id: string): Promise<AreaDetailResponse | null> {
		const known = this.#outlines.get(id);
		if (known) return known;
		const asked = getArea({ path: { area_id: id } }).then(
			(result) => {
				if (!result.data) this.#outlines.delete(id);
				return result.data ?? null;
			},
			() => {
				this.#outlines.delete(id);
				return null;
			}
		);
		this.#outlines.set(id, asked);
		return asked;
	}

	/** The areas matching `text`, or why they cannot be had. */
	async find(text: string): Promise<AreaResponse[] | string> {
		try {
			const result = await lookUpAreas({ body: { text } });
			return result.data ? result.data.areas : told(result.error, FAILED);
		} catch {
			return FAILED;
		}
	}

	/** Keep a found area, or take the one already saved under its name. */
	async keep(found: AreaResponse): Promise<{ id: string } | string> {
		const name = found.label.slice(0, MAX_NAME).trim();
		await this.load();
		const same = this.areas?.find((area) => area.name === name);
		if (same) return { id: same.id };
		return this.create(name, found.outline);
	}

	/** Save an outline under a name of its own. */
	async create(name: string, outline: AreaResponse['outline']): Promise<{ id: string } | string> {
		await this.load();
		try {
			const result = await createArea({ body: { name, outline } });
			if (!result.data) return told(result.error, NOT_SAVED);
			const { id } = result.data;
			this.set([...(this.areas ?? []), { id, name: result.data.name }]);
			return { id };
		} catch {
			return NOT_SAVED;
		}
	}

	/** Call one something else; why, when it could not be. */
	async rename(id: string, name: string): Promise<string | null> {
		try {
			const result = await renameArea({ path: { area_id: id }, body: { name } });
			if (!result.data) return told(result.error, NOT_RENAMED);
			const renamed = { id, name: result.data.name };
			this.#outlines.delete(id);
			this.set((this.areas ?? []).map((area) => (area.id === id ? renamed : area)));
			return null;
		} catch {
			return NOT_RENAMED;
		}
	}

	/** Delete one; false when it could not be. */
	async remove(id: string): Promise<boolean> {
		try {
			const result = await deleteArea({ path: { area_id: id } });
			if (result.error) return false;
		} catch {
			return false;
		}
		this.#outlines.delete(id);
		this.areas = this.areas?.filter((area) => area.id !== id) ?? null;
		return true;
	}

	/** Replace the list, for a caller that already read it (and for tests). */
	set(areas: AreaSummaryResponse[]) {
		this.areas = [...areas].sort((a, b) => a.name.localeCompare(b.name));
		this.#loading = Promise.resolve();
	}

	/** Forget what was read, for another person signing in. */
	reset() {
		this.areas = null;
		this.#loading = null;
		this.#outlines.clear();
	}
}

export const savedAreas = new SavedAreas();
