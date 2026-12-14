// The saved areas a search looks inside, for the map to draw.
import type { AreaDetailResponse } from '$lib/api/client';
import { isAreaValue } from '$lib/query/place';
import { isGroup, type Group, type Query } from '$lib/query/types';
import type { Area } from './map-places';

/** The ids of the areas a query's place conditions name, once each. */
export function areasIn(query: Query): string[] {
	const found = new Set<string>();
	const walk = (group: Group) => {
		for (const node of group.children) {
			if (isGroup(node)) walk(node);
			// A connection's own filter is about the items at its far end, which are not drawn.
			else if (node.kind === 'field' && isAreaValue(node.value)) found.add(node.value.area);
		}
	};
	if (query.where) walk(query.where);
	return [...found];
}

/** The smallest box round the outlines, or null when there are none. */
export function outlinesBox(areas: readonly AreaDetailResponse[]): Area | null {
	const corners = areas.flatMap((area) => area.outline.flat(2));
	if (corners.length === 0) return null;
	const lons = corners.map(([lon]) => lon);
	const lats = corners.map(([, lat]) => lat);
	const least = (values: number[]) => values.reduce((a, b) => Math.min(a, b));
	const most = (values: number[]) => values.reduce((a, b) => Math.max(a, b));
	return { south: least(lats), west: least(lons), north: most(lats), east: most(lons) };
}
