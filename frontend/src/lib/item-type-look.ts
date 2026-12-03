import { appearanceOf, type AppearanceType } from '$lib/type-inheritance';

/** What a list shows for an item's type: its name, icon and colour, and its parent's name. */
export type TypeLook = {
	label: string;
	icon: string | null;
	colour: string | null;
	/** The parent type's name when the type is a subtype. */
	parentLabel: string | null;
};

type NamedType = AppearanceType & { label: string };

/**
 * How to show the item type `slug` in a list, or null for an item with no type. A subtype takes
 * its parent's icon and colour until it sets its own, and a type that is not loaded (or has
 * since been deleted) is named by its slug, so something still shows.
 */
export function typeLook(
	slug: string | null | undefined,
	types: readonly NamedType[]
): TypeLook | null {
	if (!slug) return null;
	const type = types.find((t) => t.slug === slug);
	const parent = type?.parent ? types.find((t) => t.slug === type.parent) : undefined;
	return {
		label: type?.label ?? slug,
		...appearanceOf(slug, types),
		parentLabel: parent?.label ?? null
	};
}
