# Enrichment review: design

Issue #359, part of epic #356. Status: approved on 2026-11-30. This is alpha software, so details here can be revised after use.

## Intent

A person fills in an item from an outside source and stays in control of what changes. Whatever starts an enrichment (the Enrich button now, capture in #363 and bulk runs in #362 later) ends in one review: the source's values next to the item's, a tick per field, and nothing written until the person applies it. The review also shows where the values came from and can be undone.

## Goals

- One path for every entry point. The comparison, conversion and write live on the server, so bulk and capture reuse them and the browser is only the screen.
- A person can see exactly what will be written: the "New" column shows the converted value, not the source's raw one.
- Re-enriching from a stored match is quick and safe: the item's own edits are never overwritten without being shown.
- The mapping from a source's fields to a type's fields is proposed once, confirmed by the person, and remembered per item type.

## Non-goals

- Cover art and photos (#364), creating or linking related items such as cast (#368), the bulk queue and its progress (#362), and the capture-time lookup (#363). The review is built so each of them can reach it.
- Every field kind. The first version converts to the kinds below; other kinds are simply not offered as targets.

## Anti-goals

- Writing to an item without the person applying it.
- Losing a value the person typed. A field the person edited since the last apply is never ticked by default, and an apply over a changed item is refused with the usual version check.
- Blocking the item page when a source is slow or down: the review shows the source's error and the item is untouched.

## Approaches considered

A. The browser maps, converts and compares, and saves through the existing item update. Less backend work, but the rules would exist only in the browser, bulk and capture would need a second copy, and the field hashes would be trusted from the client.
B. The server previews and applies. One tested implementation of conversion, comparison and hashing, reused by every entry point. More backend work, including a port for enrichment to write items.
C. Server preview, browser applies. Less new write code, but a save followed by a separate hash report can fail in between and leave the hashes wrong.

Chosen: B, by the person who owns the product, because bulk and capture have to run on the server anyway.

## Design

**Preview** (`POST /enrichment/items/{item_id}/review`, body: the source, optionally a record id). It fetches the record (through the item's link when it has one, or the chosen record id, which links it), and returns, for each of the source's fields and the item's name, description and tags:
- the source's field and its raw value;
- the target the mapping sends it to (or none), and the value converted for that target;
- the item's current value;
- a status from the three-way comparison with the hashes stored at the last apply: `new` (the item has nothing there), `same`, `source_changed` (the source differs from last time, the item does not), `item_edited` (the item differs from last time, the source does not) or `conflict` (both differ);
- whether it is ticked by default: `new` and `source_changed` are, `same` is not shown as a change, `item_edited` and `conflict` are not.
It also returns the source's attribution line, and the item's version.

**Mapping.** Proposed by the server: a source field goes to the core field of the same meaning (title to name, description to description, subjects to tags), else to a type field with the same key or the same label ignoring case. A person can change a target in the review, and what they choose is saved to the type's source (the mapping already stored by #944), so the next review starts from it. The type editor can show it later.

**Conversion** (the value shown in "New" is what is written). A target is offered only when the value can be converted:
- text and long text: a string as is, a number as its digits, a list joined with ", ";
- number: a number, or a string that is one;
- partial date: a year number;
- web address: a string that is one;
- tags: a list of strings (core field, appended to existing tags, never replacing them);
- ordered list: a list of strings.
Anything else is not offered for that value.

**Apply** (`POST /enrichment/items/{item_id}/apply`, body: the source, the ticked fields with their targets, and the item's version). The server re-reads the record, converts again, checks the version, writes the item and the stored hashes for the applied fields in one transaction, and returns what it replaced. A version that no longer matches is refused (412) and the review is shown again. A field the person left unticked keeps its old hash, so it is still offered next time.

**Undo** (`POST /enrichment/items/{item_id}/undo`, body: what apply returned and the item's current version). It puts the replaced values and hashes back, and is refused if the item has changed since the apply. The screen offers it for the session, as a toast with Undo after applying.

**Screen.** A full-screen sheet on a phone and a large dialog on desktop, opened by Enrich. It shows the source and its attribution, the match (with Change match), then the table: tick, field, now, new, target (a select). "Accept all empty" ticks every field that is empty on the item. Mobile shows each field as a card. Keyboard and screen reader labels follow the existing editors. Copy uses "Item", "source" and "record", not provider or node.

**Sources and Enrich button.** The Sources card from #358 gains Enrich (`WandSparkles`) beside Link and Unlink once the review exists. An unlinked item's Enrich searches, links the chosen record and goes on to the review.

## Source terms

A source's terms can limit what may be kept (TrustedParts.com, for example, allows stored data for a week at most). Each provider declares how long its data may be stored, as part of the attribution and licence rules in #895. The review refuses to apply values from a source whose data may not be stored, and shows its attribution line next to the values it supplied. This design builds the refusal and the line; #895 adds the declaration, so until then every provider is treated as allowing storage.

## Constraints

- Hexagonal layers as in the rest of the backend; the review is use cases in the enrichment module, with a port to read and write items implemented in the graph bridge. Access stances and pins follow the existing ones; a write needs the item write permission as well as `enrichment:source:write`.
- Hashes are computed in one place and are of the converted value.
- No field's value is logged.

## Left to the builder

- The exact names of the use cases, routes and schemas, within the existing style.
- The hash function (a stable digest of the converted value) and where it lives in the shared kernel; the three-way comparison moves there too, as noted on #360.
- How a partly failing apply is reported (it is all or nothing, so only the refusal cases).
- The responsive layout details.

## Build order

1. Conversion, hashing and the three-way comparison (domain), with tests.
2. The item port and the preview.
3. Apply and undo.
4. The review screen.
5. Enrich on the Sources card.
