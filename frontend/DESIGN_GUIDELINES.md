# Menagerist Frontend Design Guidelines

Binding product and UX rules for contributors and coding agents. Engineering patterns belong in [README.md](README.md); implementation rationale belongs in [DECISIONS.md](../docs/DECISIONS.md).

## Reading guide

For UI work, read §§1–3 and §24, then the sections relevant to the change. These are requirements, not a claim that every feature is already implemented; do not expand a task to build unrelated features.

| Working on                                  | Read                                |
| ------------------------------------------- | ----------------------------------- |
| Layout or navigation                        | §§4–6, 19, 23                       |
| Browsing, cards, filters or search          | §§7–8, 18–19                        |
| Adding, editing or custom fields            | §§9–10, 15–17                       |
| Empty, error, loading or destructive states | §§11–14                             |
| Controls, keyboard, themes or motion        | §§20–22                             |
| Reviewing a screen                          | §26 and the relevant sections above |

Section numbers are retained for existing design references.

## 1. Purpose

Menagerist makes personal collections and knowledge approachable without requiring users to understand the underlying graph model. Users discover advanced capabilities when useful; basic collection management needs no configuration.

## 2. Design System (binding)

Use shadcn-svelte (preset `bK0zvfkNE`), Tailwind CSS and Lucide icons. Reuse existing components and compose established patterns before creating bespoke UI. Use the existing colour, spacing and component tokens; do not introduce competing scales. Fixed-choice value pickers use native selects (§15).

## 3. Core Principles

### 3.1 Plain language

Use the terminology in §24. Users should not need database, schema or query knowledge.

### 3.2 Collection first

Images, titles and identifying information take priority over metadata and controls. Aim for a calm, compact collection experience rather than an admin panel (§21).

### 3.3 Progressive disclosure

Adding, finding, viewing and editing an item must work with zero setup. Put advanced or rarely used options behind expandable sections.

### 3.4 Minimise decisions

Infer, suggest or default where reasonable. Start with “Add item”, not a sequence of type, collection, schema and template choices.

### 3.5 One obvious action per screen

Collection → Add item; first-run empty collection → Add your first item; search → Search your collection; item detail → Edit; missing information → Add information.

### 3.6 First-run experience

The empty collection is the onboarding: show a warm “Add your first item” action, without a setup wizard, tour or dismissal modal. Do not require category, field or collection configuration first. If items previously existed or were recently deleted, use the standard empty state (§11).

## 4. Mobile First

Design for touch from the start: short forms, little typing and no horizontal scrolling for normal content. Generous 44px hit areas and visible text labels apply to coarse pointers (`pointer-coarse:`); with a mouse or trackpad the compact sizes apply (§21). Use responsive image grids and the interaction patterns in §23.

## 5. Responsive Layout

| Viewport | Navigation and layout                                                                   |
| -------- | --------------------------------------------------------------------------------------- |
| Desktop  | App sidebar, expanded from 1280px; the burger collapses it to an icon rail              |
| Tablet   | Icon rail from 768px; do not reproduce the full desktop sidebar                         |
| Mobile   | Compact header with a burger that opens the sidebar as a drawer, plus bottom navigation |

Pages choose one of four widths: `fluid` for grids, tables and dashboards (capped at 2200px and centred beyond it), `reading` (64rem) for item detail and list-style settings, `form` (48rem) for short forms and `narrow` (24rem) for sign-in and setup. Tile grids add columns as the screen widens instead of stretching tiles. The app sidebar holds Home, Items, Collections and Explore (and Sources, while an enrichment source is turned on), then collapsible Library, Account and System groups (Administration entries only for accounts with the permission), with Settings and API docs at the bottom. Its state is remembered per device; phones keep the bottom bar as well. Rail items have tooltips and the same accessible names as the expanded labels.

**Home** is a dashboard: totals (exact counts from the server, "1,000+" never needed below 100,000), Newly added (the true newest items), a Totals block under the counts (the sums, averages and extremes of money and number fields over every item, one value per currency, edited and reset as on a collection page, §7a-i), Tidy up (No photo, No description, Not in any collection, No item type; each opens the Items page with exactly that filter) and blocks for collections, item types in use and recently edited items (the ones the person worked on last, so a bulk change or an import never pushes one up; each says whether it was **Added** or **Updated**, and how long ago). Any collection, manual or smart, can also be shown on Home ("Show on Home" on its page, a pressed toggle while shown); each gets its own section with its count and newest items, in the order chosen, and a button to take it off. The choice is the person's own and follows them to every device; it applies at once and goes back if it can't be saved, and up to 50 collections can be shown. Up to six **cards** can be added under the Totals block ("Add a card"): each has a title, looks at all items or one collection, and shows totals the person adds to it, any of which can be split by item type or tag; a card is renamed or has its collection changed from its pencil button, and taking one off offers Undo. Every figure comes from a server count or a server-sorted list, never from a partly loaded one, and counts only item types the person actually uses. **The item page** shows the cover in a sticky left column from 1024px, with the details beside it and, from 1536px, a side panel for connections, collections and files; below 1024px it is one column with the cover first. Its Collections card lists the manual collections holding the item, each with a remove button, then the smart collections whose conditions it matches, marked Smart with a dashed outline and no remove button (the conditions decide membership); Add to collection offers manual collections only. An item with no cover keeps the column, holding the type placeholder and "Add a photo" (§7b). **Surprise me** (a shuffle icon button on Home and on a collection's header) opens a random item: any of yours on Home, only that collection's on a collection page, and says "Nothing to pick from yet" instead of navigating when there is none.

Uniform, scannable lists in settings and admin (users, devices, backups, scheduled tasks, recently deleted) are tables from the `md` breakpoint up and stacked cards below it. Use `DataTable` with `wide` from `$lib/viewport.svelte` so only one layout exists in the DOM; keep every row's action reachable by the same accessible name in both.

## 6. Navigation

Core destinations are **Collection**, **Search** and **Explore**. Keep “Add item” easy to find at every breakpoint. Settings stay visually secondary (the bottom of the sidebar); occasional features appear contextually rather than becoming navigation destinations. **Sources** is the one destination that depends on the server: searching outward at the enrichment sources is a place of its own, but only while a source is turned on, so it is hidden otherwise. It shows the best few records of each kind, with See all for a kind that has more; a kind on its own is one list that loads more as it is scrolled (§19). The search popup stays with a person's own things: while a source is on, one row opens Sources with the words typed. The top bar holds the burger, the logo, the search field, New item, the theme toggle and the account menu. A record with a page of its own opens from **anywhere on its card**, its button (Add, Open) sitting above as its own target; an item matched to a record links to that page (**View record**) on its Sources card. The Sources card sits below Connected to, since connections are what is read and sources are where it came from; it folds away (the choice is remembered on the device, and a closed card says which sources the item is linked at), and it opens itself for a review asked for in the address.

## 7. Collection View

Support grid/list views, search, filtering, sorting, infinite scrolling and responsive layouts. Default to a visual grid. Cards show enough to identify an item; avoid excessive metadata, badges, controls or decoration.

An item type may choose up to **three highlighted fields**, excluding long text. Show at most **two on grid cards**, **three on list cards**; omit empty values. A table field can be highlighted through one of its columns, which shows that column's value from the table's last row, labelled "Table · Column". Cover and title retain priority. Highlights use single-line truncation (§7c).

### 7a. Filtering

- Use chips or a panel, not query expressions or a query builder.
- Offer values present in the user's collection. Combine filters with AND behaviour expressed in plain language.
- Keep active filters visible, individually removable and clearable together.
- Use labels such as “Signed”, “Format: Blu-ray” and “From the 1990s”.
- Zero results explain the filter effect and offer to clear the relevant filters.

### 7a-i. Totals

A collection with items shows a quiet row of totals under its count: label above, value below, never a card or a chart. With nothing chosen it picks automatically (up to three money fields added up, up to two number fields averaged); an empty collection, or one with nothing to total, shows none.

- Money is never converted: each currency is its own value, side by side ("£15.50 · US$3.00").
- A control beside the row edits them. Editing shows a remove button on each total, **Add a total** (a field, then Total, Average, Lowest or Highest; dates take Earliest or Latest) and **Use automatic totals**. Removing from the automatic totals turns them into the person's own list, even an empty one.
- Totals describe the whole collection, not the narrowed view.

### 7b. Image Handling

- Keep one aspect ratio within each collection grid. Default to **2:3**; category types may specify another ratio (for example 16:9 or 1:1).
- Missing, loading and broken images use a full-size placeholder showing the item type's icon in its colour (a type with none, or an untyped item, shows the generic package icon in the neutral tone). Never collapse the card or show a broken-image icon.
- On the item page the placeholder fills the cover column and carries an "Add a photo" drop-or-browse area that uploads and sets the cover, so a missing cover is an invitation rather than a gap.
- Lazy-load images without blocking cards. Fade loaded images in over **150 ms**, or show instantly for reduced motion.
- Placeholders must work in both themes.

### 7c. Truncation Rules

| Content                                          | Treatment                                                |
| ------------------------------------------------ | -------------------------------------------------------- |
| Card/list titles, card secondary information     | One line with end ellipsis                               |
| Detail titles, connection cards on the item page | Wrap fully; never truncate                               |
| Card descriptions/long text                      | Omit                                                     |
| Detail descriptions/long text                    | Full text, or “Show more” beyond roughly five lines      |
| Tags/chips                                       | Fixed maximum width, ellipsis, full label on hover/focus |

Break at word boundaries before the ellipsis. Make full truncated content available on hover/focus, tap/long-press, or the detail view.

### 7d. Bulk Actions

Enter selection explicitly through Select, mobile long-press or desktop checkbox reveal; never make selection the default. Show selection controls, a count, Select all and an exit without acting. Support delete, tag and, where applicable, remove from collection/move to category.

Bulk deletion follows §14 (“X items deleted → Undo”). On mobile use a bottom action bar, not a precision dropdown.

**Export.** The selection bar's Export saves the items picked as a file that imports again, with their types, saved lists and the connections between them. Without a selection, a download icon in the page's top row, beside Share and Import, saves every item the list shows (its name and tooltip read "Export all Vinyl items", or "Export these items" once a search or condition narrows it), however many pages that is; it sends the list's own filter and the server finds the items, and the icon spins while it works. There is no limit on how many. Every Export, here and on an item, a collection, item types, connection types and saved fields, first says what the file will hold, counting what was chosen and what comes with it ("The file will hold 3 items and 1 item type."), and saves nothing until the person confirms; places that would be rounded are said in the same step. When any item has a picture or a file, the step asks instead: **With pictures and files** saves a zip and says how many and how large, **Details only** saves the small file. Photos leave without the place they were taken unless the person ticks to keep it. Lists of item types and connection types can be selected and exported as one file; the selection clears once it is saved. The button is hidden from people who may not export.

Shipped on My items and collection pages, in list and grid views, and on the Connections list in the Library, where the bar offers Remove (search results and Home have no selection yet):

- Select (or a touch hold on a card) starts selecting; Done leaves it and changes nothing. Leaving the page or switching collection also ends it.
- The bar offers Delete, Tag, Add to collection and Connect, plus Remove from this collection on a manual collection. Each action is one all-or-nothing request: if any item no longer exists, nothing changes and the page drops the missing ones.
- Select all is a three-state checkbox that reflects only the rows in view and acts only on them. It takes the rows loaded on screen, never the whole result.
- The selection survives a new search or filter within the page, and the bar says how many selected items the view hides (“3 selected, 2 not in view”). One action takes at most 200 items, hidden ones included; a pick past that says so in a toast. Undo, or a refused delete, picks the items again.
- Delete hides the items at once and sends nothing for 5 seconds, so Undo needs no restore; leaving the page sends it immediately.

## 8. Search

With a mouse on a screen at least 768px wide, search is the field in the top bar and its results open in a dropdown beneath it: `/` focuses it, arrows and Enter choose, Escape clears the text and then closes it. Touch devices and phones keep the full-screen search sheet.

Search reads the page you are on: what you are looking at ranks first and everything is still searched (on a collection page that collection's items lead under "In this collection"; on admin pages Settings and Scheduled tasks lead). Everyone finds their own preferences, each opening Preferences at that preference, highlighted. Administrators also find individual settings and scheduled tasks, the same way; people without access never see them.

Search is fast, forgiving and natural-language friendly: examples include “matrix”, “signed items”, “things from 1999”, “keanu reeves” and “recently added”. Never require query syntax; offer useful fuzzy/browsable results where possible.

Search the name, description and every text/number detail, including fields absent from cards. Explain hidden-field matches in one muted line, for example “Matched in Director: Ridley Scott”. Group result kinds where useful using collector-facing names (Items, People, Collections, Tags).

## 9. Adding Items

Start with an item name and Continue, not a large form. Infer the type, suggest/enrich information, apply defaults and avoid duplicate questions. Optional information can be skipped.

**Already own it.** Adding an item warns when you may have it: on the New item form and in Quick capture, once a type is chosen and the name is typed, "You may already own this: a Book called “Dune”" with an "Open it" link when an item of that type has the same name (case and accents ignored, and only within the chosen type, as a book and a film with one title are not the same thing); a CSV import's preview does the same for each row it would add, under "Names you already have" ("You already have an item called Alien", the name a link opening in a new tab), with a box to leave each row out and a button to leave them all out or add them all back, and a row recognised by its key is never flagged; and under a source's record, the same line when items are already matched to it. When there is no such item but one of the type has a name a typo away (“Dun” for _Dune_), it says "You may already own something like this" instead, with the same link and no "Add another copy", as it is not the same thing. It is only a warning: saving is never held back, as owning two of something is normal. A namesake also offers "Add another copy", which opens the Duplicate dialog for the item you have (its choices, and a link back to the original, are the same as on the item page) and, once the copy is made, opens it and leaves the half-filled form or Quick capture sheet behind.

### 9a. Item Type Detection

Choosing a type is one searchable picker everywhere (new item, Quick capture, and the item page while it has no type): the types you have items in come first under "In use" with their counts, the rest under "Other item types", and typing a name that matches nothing offers `Create "name"`, which creates and selects it in one step. Each type can have an icon and a colour (a fixed palette), set in the type editor with a search over the icons, a name shown on hover or focus, and a dice button that picks both at random. The picker opens on a curated set with hand-written search words; typing also finds any other Lucide icon by name, listed after the curated matches. Those other icons are one separate chunk, fetched the first time it is needed (a search, or a type that uses one) and kept in the service worker's precache so it works offline; until it arrives, the generic icon stands in. In the type editor, a field's ⋮ menu has **Move up** and **Move down**, within its section if it is in one, **Move to Buying** for each other section (to its end; not a table, which cannot be in a section) and **Move out of section** (to just below it), and a section's own ⋮ menu moves the whole section; the ends are disabled, the new place is announced ("Size moved to place 1 of 3"), and the order saves with the type. It is the order of the item page, the new-item form and Quick capture. There is no dragging: the menu works the same with a keyboard, a screen reader and touch.

A barcode scanned in Quick capture is looked up at the chosen type's turned-on sources before the item is saved. One record is used at once: it names the item if no name is typed, a line says "Filled from Open Library" with Undo, and saving matches the item to the record and fills its empty fields. Several records are listed to choose from; none, or a source that is down, adds no step and never blocks saving.

**Subtypes.** An item type can be a subtype of another ("Poster" of "Memorabilia"), one level only. Wherever a type is shown where there is room, a subtype carries its parent before it with a small muted `ChevronRight` between ("Memorabilia › Poster"); in a card or a narrow row it is just "Poster", with the full name as its tooltip and "Poster, a subtype of Memorabilia" for a screen reader. Every picker and select that lists types draws one list: types with no family first, then each parent under its own name as the heading with its subtypes indented beneath it and a rule between groups, so the single and multiple-choice pickers look and behave the same. In the type editor the choice is "Subtype of", with the parent's fields shown read-only under "Fields from Memorabilia" and, on an item, tagged "From Memorabilia". Changing the parent asks only when fields are at stake ("Merge the shared fields?", "Make Action figure a top-level type?"), says what happens to each, and never changes an item's values. On the Item types page a parent shows its subtype count and its subtypes indented beneath it, and a search that matches one brings the other. **Connection families.** A connection type can be a subtype of another too ("Parent of" under "Family"), chosen with the same "Subtype of" select. Lists and pickers name a subtype "Family › Parent of", keep a family together with its parent first, and find it by the family's name; in a search condition the parent is marked "(and its subtypes)". On an item page a family's connections sit together in one tinted section headed by the parent's name and total, with each relationship below it; a parent used on its own has no section. An end a subtype leaves unlimited says whose limit it takes. A type with subtypes cannot be deleted, and says which to move or delete first. **Enrich from.** When editing an item type (not while one is created, as the choices belong to a type that exists), an "Enrich from" section lists the outside sources the type uses, each with a native select for the kind of record it searches (a Movie type picks "Movies", an Actor type "People") and a remove button, then an "Add a source…" select that offers only the sources an administrator has turned on. The section is hidden when no source is on and none is chosen, so a type with no source looks as it always did. A chosen source that has since been turned off stays listed as "Turned off. Ask your administrator.", so the choice is not lost. A subtype that has chosen none says it uses its parent's sources. It saves with the rest of the type. **Sources on an item.** An item whose type uses a source that is turned on shows a "Sources" card in the side column, one row per source with a status line ("Not linked to a record yet" or "Linked to a record at Film database") and one icon button: Link (`Link`) opens a dialog that searches the source from the item's name and links the record you choose, and Unlink (`Unlink`) forgets the link. A whole collection ("Link whole collection to sources" in its header) or every item of a chosen type ("Link all … items" under the type chips, while nothing else narrows the list) can be linked too, up to 1,000 in a run, which the dialog says when there are more. Several items are linked at once from the selection bar's "Link to sources" (after a dialog saying what it will do), which opens the run's own page: its progress, Pause, Resume, Cancel run, an Undo that asks first, and a "Needs you" list of items to pick or retry, each linking to the item; the Sources page lists the latest runs under "Recent linking". What the runs leave to do (matches to confirm plus details to fill in, not counting undone runs) shows as a "N items are waiting for you" row on the Sources page that opens "Waiting for you", which lists the runs holding each kind; dismissing, choosing, filling in or undoing takes it out of that count. The sidebar's count beside Sources (a dot in the rail) is only what came after the person last opened that page, and opening it clears it on every device (a hidden per-person setting). Above those runs, "Waiting for you" has a "Gaps in your collection" section: a "Scan my collection" button starts a scan run (shown as "Scanning N items", with "N gaps found" in its line), and each gap it found is one row ("The Matrix Collection", "You have 2 of 4 films", "Missing: …", with "or more" after the total where the source shows only part of a group) that opens the source's own page for the collection, director or author, where a missing work is added. An eye-off button sets a gap aside; "Show set aside (N)" lists those, each with an eye button to bring it back. Gaps are not counted as waiting, as nothing in them needs an answer. Below the gaps, "Connections you could make" lists items whose cast or crew include two or more people the person has but is not connected to ("The Matrix", "2 people you have in cast not connected", then their names); a row opens the item, where the connection is added, and can be set aside like a gap. The Sources page always links to this page ("Gaps and connections in your collection" when nothing waits), and "Since you were last here" says "N new findings in your collection" for those first found while away. A run's line also says how many items a source could not be read for ("N could not be read"). The dialog's "Also find details to fill in" makes it a fill run: once an item is linked (wherever a shared id leaves no doubt) its sources are read as the item's review would and the run page lists "Ready to fill in" items with the details found; "Fill in N items" (or "Fill in" on one row) writes only what the review ticks by default, never what the person edited, and each write has the review's own undo. Where the item is linked elsewhere and a shared id identifies one record at this source, the dialog shows it first under "Same record as your other links", and not again among the search results; a name that only matches exactly is never pinned. A source without a link also shows what was found for it ("Also found at Wikidata: …" with Link), looked for after a link is made or on "Find at your other sources", never on opening the item, with "Link all" when there are several. Each result in that dialog is one row that is a single button: the title with the source's name beside it, then the lines the source gave to tell records apart (a book's author and year, publisher and ISBN), and a Link or Choose label at the end. The source words the lines, so a row needs no knowledge of what it shows; a source with fewer facts gives fewer lines. When any result has a picture (a book's cover) every row keeps a portrait box at its start, so titles line up; a row with no picture, or one that fails to load, leaves the box empty. The picture is decoration (empty alt text), is fetched through this server when shown, and is never saved on the item. Neither changes the item. The card is not drawn when the type has no source on, so such an item looks as it always did. **Enrich** (`WandSparkles`, "Enrich from Open Library") opens the review: from a matched item straight away, from one that is not matched after finding the record (without matching it). The review is a large dialog, a sheet on a phone, with one row per field of the record (a card on a phone): a tick, the field, what the item holds now, what the source has (the value that would be written), and a native select for the item field it goes to. A field the item has nothing in, or that the source has a newer value for, is ticked; one the person changed is not, and says so ("You changed this", "You and the source both changed this"). New tags are added to the item's own ("Adds to the tags"). Choosing a field for a source field ticks it and reads the review again so the value shown is the one that would be written. "Accept all empty" ticks every field the item has nothing in. Apply shows how many fields it writes and is disabled with none ticked; a source whose terms allow no storage shows the same review read-only, without Accept all empty. After an apply the item refreshes and a toast offers Undo for ten seconds (the server keeps it for an hour, while the item is unchanged); if the item changed while the dialog was open, the review is read again with a message. Where fields went is remembered for the type.

Detect from the name on a best-effort basis. Prefill confident matches; show ambiguous suggestions inline for correction; fall back to a generic item when detection fails. Always allow changes and use category names, not internal identifiers. Detection never blocks progress.

Incomplete data is better than blocking a save. Only information truly necessary for a record to exist (for example its name) may block creation; category “required” fields are advisory (§16a).

## 10. Editing Items

An item's type can be changed or removed at any time from the picker under its name (the same picker as §9a, with "No item type"). Values are never deleted by a type change. When the new type has no field for some of the item's values, a confirmation lists them and says they stay on the item as plain fields; otherwise the change applies at once with an Undo in the toast (§14). If the item has a field of its own with the same name as a field of the new type, the change is refused with an explanation instead of guessing which wins.

An item's **Sources** card lists its actions in the order the item needs them, each with a short line saying what it does. Once linked: **Enrich** ("Fills empty fields from your linked sources") leads, then **Fill in from all sources** ("Choose each field from every linked source") and **Look for possible matches** ("Search your other sources by name"). With nothing linked, **Look for possible matches** leads and Enrich follows, since it can then only link by an id the item holds, such as an ISBN. A record offered to link has **Link** (link only) and **Link and enrich** (link, then fill the item's empty fields at once with Undo, as Enrich does); the pressed one shows its progress (§13a) and the others wait.

Put important information first. Group advanced or rarely used information into expandable sections; do not show a wall of empty fields. Keep the experience consistent across item types.

## 11. Empty States

Explain what the user can do next and provide the action. Distinguish first use (§3.6), an emptied collection and a search/filter with no matches (§7a). “No items found” alone is insufficient.

## 12. Errors

Use readable explanations and recovery actions, never raw exceptions, HTTP codes or backend identifiers. Tie validation feedback to the relevant field: “We couldn't save this item. Check the highlighted information and try again.” Preserve entered data.

### 12a. Network & Offline States

Menagerist requires a connection; do not queue offline writes or add offline synchronisation.

- Distinguish detectable offline failures from server/unknown failures, with Retry or reload guidance.
- Failed reads keep available cached/stale content visible and mark it as potentially out of date; do not block the whole interface.
- Failed writes show an error at the action site.
- Non-critical background failures, such as enrichment lookups, fall back quietly without interrupting the flow.

## 13. Feedback

**Cursor.** Everything that can be pressed shows the hand, whether it looks like a button or not (a card, a row, a menu or list item, a chip, a checkbox and its label, a `summary`), and anything disabled or `aria-disabled` shows the arrow. One rule in `routes/layout.css` sets both; components add no cursor of their own, except ones that mean something else (grab for dragging, help, text), and a test holds them to it.

Give meaningful actions lightweight feedback. Use inline feedback for visible results and field errors; toasts for out-of-view/background completions and Undo. Routine confirmations do not need modals. Toasts announce themselves without taking focus (§20a).

### 13a. Loading States

- No indicator for operations expected under **300 ms**; provide one for operations that may take longer.
- Known layouts/initial content use matching skeletons; unknown layouts or in-place actions use spinners. Never show both together.
- Inline actions show progress on their trigger. Full-page loaders are only for hard navigation with no partial content available.
- Reduce or remove skeleton shimmer for reduced motion; keep the placeholder shape.
- A skeleton mirrors the content it stands in for (same grid, card or row shape and heights) and lives beside it (`node-skeleton`, `list-row-skeleton`), so the content replaces it without shifting. A paging list's foot is `list-foot`, which owns the spinner (shown only once rows exist), the end-of-list message and the retry; see §19. Page loaders are never hand-rolled spinners; a test enforces this.

## 14. Confirmation vs. Undo

Do not confirm harmless or easily reversible actions. Prefer Undo for reversible destructive actions; use confirmation for irreversible, hard-to-undo or surprising actions, explaining what is lost. Do not require both confirmation and Undo for the same action.

Undo toasts last **5 seconds**. Defer the destructive action until the timeout or navigation away, whichever comes first; navigation commits immediately. Use the same window for single/bulk deletions and connection removal.

Removing a saved category field archives it and preserves its values. Restore it through “Removed fields”; only permanent deletion of its values needs confirmation. Unsaved fields can simply be removed.

## 15. Forms

Use clear labels, useful explanations, sensible defaults and few required fields. Preserve input after validation failures. Validate at useful moments rather than every keystroke, with helpful copy.

Heavy create and edit forms (a type with its fields, for example) open in a large dialog from a compact list, rather than expanding inline; on phones the dialog is a full-screen sheet. Closing an editor with unsaved changes asks "Discard changes?" first. If the session ends while an item is being added or edited, the input is kept on the device and, after signing in again, the form asks "Restore your unsaved changes?" with Restore and Discard; a photo that could not be kept, or an item changed meanwhile, is said in the prompt. Content that is grouped on a page (sections of presets, sections on Home) sits under a collapsible heading whose open state is remembered. A long settings page (the instance settings) instead shows one section at a time, picked from a list beside the page (a select on phones) and named in the URL as `?section=`; a link to `#setting-<key>` opens the section holding that setting and highlights it. A person's own preferences (Settings → Preferences) are grouped the same way, with the list of sections shown only once there are two or more; they apply as soon as one is chosen, with no Save button; one they have changed can go back to the default, which may be the server's, and while offline they cannot be changed and the page says why. Choices that are made elsewhere in the app, such as which collections and totals Home shows, are kept the same way but not listed there. Dates and times follow the person's time zone, date order and clock everywhere; a calendar date (a release date) reads the same in any zone, and a time names its zone only when it is not the device's.

Every search box is a `ui/search-field` (the themed input with its own Clear button, not the browser's), so they look and clear alike; do not hand-write a `type="search"` input.

Fixed-choice value pickers default to **native `<select>`** (`ui/native-select`) for mobile and accessibility support. Exceptions:

- Searchable or rich options need a suitable custom picker.
- A choice of several values from a long list uses a popover of checkboxes with presets for the common sets, applied when it closes (the Sources page's Look in, `kind-picker`), not a multiple `<select>`.
- Actions use `DropdownMenu`, not a value select. Its trigger for a row's or card's other actions is the vertical dots icon (`MoreVertical`), one per row, beside that row's other icon buttons; the horizontal ellipsis means hidden content (a collapsed breadcrumb), never a menu.
- Open-ended, user-authored options (such as categories with “+ New”) use a chip/search picker.

## 16. Metadata Presentation

Show “Details” or “Information”, with readable labels and values. Hide internal keys, raw type strings, database types, foreign keys and UUIDs (§24). Optional data stays optional throughout an item's life.

**Places.** A place reads as its name with the coordinates beneath, and offers a map, **Open in maps** and **Copy**; a list cell has the same as icons. It is entered as coordinates or a map link in one box, or chosen on a map, by address or with **Use my position**, which is asked of the device only when pressed. Nothing that sends what was typed elsewhere is on until an administrator turns it on, and maps disappear when they are turned off. A field with a lower **Precision** shows rounded coordinates and no name everywhere, and a download that rounds places says so before the file is saved.

Categories and relationship types may define suggested fields; this collector-authored concept can be shown without exposing JSON Schema internals. Types without a schema remain fully freeform.

### 16a. Category & Relationship-Type Schemas

Define fields once in **Settings → Categories / Relationships**, not per item. Show category fields prominently and item-specific custom fields underneath.

Each field has a **Label**, a plain-language **Kind** and an optional **Required** flag. Derive internal keys; never ask the user to enter them. Use full labels, not abbreviations such as “Req”.

| Kind      | Entry widget                                    |
| --------- | ----------------------------------------------- |
| Text      | Single-line input                               |
| Long text | Multi-line input                                |
| Number    | Numeric input                                   |
| Yes/No    | Toggle switch                                   |
| Choice    | Select or radio buttons                         |
| Date      | Date picker                                     |
| Rating    | Stars, numeric scale or slider, where supported |

This is an interaction reference, not an exhaustive inventory of shipped kinds. For supported kinds and extension mechanics, see [field-types.md](../docs/field-types.md). Use the same kinds and widgets for category fields and freeform details.

**Required is a completeness signal, never a save constraint.** Flag missing information visually or through an appropriate smart group. Attribute values still undergo validation; advisory required flags do not block saves. The distinction is recorded in [DECISIONS.md](../docs/DECISIONS.md).

### 16b. Freeform Custom Fields

Any item can have additional fields, using the same Label + Kind flow. They do not change the category schema. Repeated labels may suggest a category field, but do not automatically formalise them or nag the user.

Generate hidden keys so duplicate labels cannot collide or overwrite category fields. Labels have no name-length limit. Allow at most **50 extra details** per item and preserve their insertion order across saves.

## 17. Relationships & Connections

Show connections in natural language: the connected item's name and relationship (“Keanu Reeves — Actor”), not graph structure. Standard UI follows §24. A deliberately advanced Explore experience may use technical framing only where explicitly appropriate; prefer “Connections map” even there.

An item's **History** card is closed until asked for, and lists changes newest first, a page at a time: what happened, who did it and why where it was not a plain edit, and how long ago (the exact time on hover). A change lists each value as was → now; something made or removed lists none. A connection reads as this item reads it, with the other item's name. A picture or file reads as a title alone ("Photo added: cover.jpg", "Made the cover", "File renamed: a.pdf to b.pdf"), with no values listed.

A change to an item's details offers **Undo this change**, after a one-line confirmation. It puts back each value that has not changed since and says in a toast what it left alone; an entry that a later undo has already put back offers none. An undo is a new entry titled “Put an earlier change back”. A connection added, removed or changed offers the same, from either end's history: it takes the connection away, brings it back (unless an item it joined is gone) or puts its details back. Deleting an item type that items use offers Undo in the toast, which puts back the type and the items that lost it. An item type's or connection type's History card offers it on a change to the type's own details, and closes the editor afterwards so it is not saved over what was put back. A picture or file added, removed, renamed or made the cover offers the same, putting it back on the item or taking it off, and the Files card refreshes. A collection has a History card of its own, closed until opened and placed under its title, listing what was renamed, redescribed or given new conditions, and how many items were added or removed; it offers no undo yet. The Edit list dialog ends with a History card of the same kind, with a list's label, version and a note that its contents changed. A collection's History card and the Edit list dialog's offer **Undo this change** on a change that can be put back, in the same way as an item's, and reload what they show afterwards; a list's dialog closes, as a type's editor does. The server settings page and the Preferences page each end with a History card of the same kind, listing what was changed, with each setting's name and its old and new value, and going back to the default; it offers no undo, and a person's own is theirs alone. An entry of a bulk action also offers **Undo the whole bulk action**, with its own confirmation, which does the same for every item the action touched and says how many were put back. An import is undone from **Earlier imports** on the Import items page instead, after a confirmation that says what will happen: its items move to Recently deleted, and anything changed or used since is kept and listed with the reason.

An item type's or connection type's editor ends with the same **History** card, also closed until asked, newest first. A change lists what moved as was → now; each field is named by its title and says added, removed or what differed in its definition ("title: Region to Area"). Making or deleting a type, and removing a field's values from every item, read as a title alone.

On an item's page, connections are **cards grouped by relationship**, in the order the connection types are listed: each shows the connected item's picture (or its type's icon), name and type. The connect box lists each relationship **read either way** as far as this item's type allows ("Signed" on a person, "Signed by" on a signature; a directed relationship with no reverse name reads "Signed (other way round)", and one with no direction is listed once and shares one group), and what it searches and offers to create follows the reading chosen. A group heads itself with its name and count, offers **Add** where this item can start that reading, scrolls sideways on a phone and is a grid on wider screens, and shows eight until "Show all". Once a relationship is chosen, the connect box also offers, after the matches, to **create** the item it points at: the typed name, or this item's own while nothing is typed, as each type the other end allows (and with no type where it has no limit). It creates and picks the item without leaving the page, and a name already picked is not offered. Items already holding that name are listed first as ones you already have, and creating becomes **create another**. Where the new item's type has sources, a dialog then shows what each holds under its name, to **Link** the right record at each and **Fill in**; nothing links or fills in by itself, and closing leaves a plain new item. **Duplicate** can make the copy as another item type: the name is kept, the details with nowhere to go are named with a box to copy them too, collections start unticked, the copy can be connected to the original, an item of that type already holding the name is pointed out, and the same sources dialog follows. In the item type editor, each source under **Enrich from** lists its **saved mappings**, to change or forget; one pointing at a field the type no longer has is marked and not saved again. Where two sources or more send to the same field, the editor lists it under **Where these fields come from**, to choose the source that wins for it; with no choice the first source in the list wins. In a review, values matching none of a field's choices are listed under **Not a choice yet**, each with an unticked box to add it; ticking reads the review again with the choice in place. On the item's **Sources** card, **Enrich** fills the item's empty fields in one click from every source that is certain, and says what it did ("Filled 6 fields from TMDB") with **Undo** and **Review**; a value the item already holds is left alone and counted, and when nothing is certain it says why instead of guessing and offers the review. A relationship type may highlight up to **two fields** below the connected item. Its edit button opens an **Edit connection** sheet using the same field widgets as items. Removal uses Undo (§14).

**A name that matches no item.** A name in a field that reads as an item's name (a book's author) links to that item when one matches. When none does, the name offers to make one: a popover lists each item type with the connection it would get ("Person · Written by"), and choosing one makes the item and the connection together, with an Undo that removes both.

**Connections list.** Library › Connections lists every connection in one table (a card each on a phone): the two items with their pictures or type icons, the connection read from the first item's side (with the way it reads the other way, or that it reads the same both ways, and the details its type highlights), and when it was added. It narrows by connection type, by an item (the chip "Connections of …", reached from an item or a connection type's "Show connections"), and by the search box, which finds a type, any text in a connection's details or the name of either item. **Filters and Sort by are the Items page's**, in the same dialog and chips with the filter in the address (`?f=`): a condition is a field of a connection type (a place on a location field included), its text, or its connection type, and the order is oldest or newest first, recently updated, or by a field's value or distance; the search box and type select join the filter as they do there. Each row has Edit connection, the same dialog as on an item's page with its files, and Remove with an Undo; Select ticks several to remove together, with one Undo that picks them again. A connection type's row on the Connection types page shows how many connections use it, with links to them and to the items that use it. **Save as collection** (shown once there is a filter, a search or a type) keeps the search under a name, as Save as smart collection does for items; the collection is listed with the others, badged Connections and counting connections, and opens on this page with its search as the filter, headed by a bar with its name, count, Rename and Delete. Changing the filter then offers Save these conditions. It holds no items, so it is never offered when adding an item to a collection. The one-item view (`?item=`) is not saved.

**Explore → Map** shows where items are, narrowed by the same search box, item type and Filters as Items (kept in the address, with no sort). Places close together on screen share one numbered marker; tapping it zooms in, or, where they are all at one spot, lists them in a card over the foot of the map. The line under the map says how many places are in view and how many matching items have none. Coming back from an item finds the map where it was left.

**Explore → Connections map** shows items as dots and their connections as lines: around one item, up to three steps away, among the items a search or filter finds, or with nothing asked for, everything. A collection's page has a link to it, narrowed to that collection. A dot has its item type's colour, is bigger with more connections, and is named once zoomed in enough to read, where there is room; the start has a ring and is always named. Two items share one line however many connections they have, with an arrow where the direction means something. At most 500 items are shown, the nearest first, or the most connected of everything, and the page says when there are more. Controls on the drawing are solid, so nothing shows through them, and are icons only on touch as well, where their words would cover it. The drawing is a picture, hidden from screen readers, so the page says in words what it shows. With reduced motion it appears already settled.

**Display** on the map changes how it is drawn: colour by item type, icons and arrows (both off to begin with), items with no connections here, dots bigger with more connections, when names show, dot size and spacing. The choices are kept on the device and not in the address, so a link shows the map the other person's way. Hiding items says how many are hidden, and the list still has them. Search, find and list are never in there: it is for looks only.

**Saved views.** **Save view** on a page of Explore keeps it by name: the search, item type and filters, and what only that page has (a map's location field and position; a connections map's start, steps, connection type, Display and whether it is read as a list; a timeline's period, date, order, Details and lanes). Its page is the same page with the view's name as the heading. Once anything is changed a bar says "Changed since you saved it", with **Update**, **Save as new** and **Back to saved**; putting it back by hand takes the bar away. Display on a saved view is the view's own and leaves the device's usual choices alone. A map is saved where it is, unless the person unticks that, and then it opens on every place found. A view holds no items: it shows what matches when it is opened. Explore lists them by name under its own pages. A view's menu, there and on its page, edits its name and link and deletes it, with Undo; Recently deleted has a tab for them, and the search popup a group.

Picking a dot, or finding it by name, fades everything it is not joined to, names its connections as read from it, and opens a card: its picture, a link to its page, what it is joined to here, and **Start from here**. Hovering does the same without the card. A press on nothing, Escape or the close button lets go. **List** shows the same items and connections in words, each opening to what it is joined to, for a screen reader, the keyboard or anyone who would rather read; the address keeps the choice. An item with connections has **See on the map** beside **Connected to**. The views of Explore share the search, item type and filters, which go along when the view is changed.

**Map view.** My items and a collection offer **Map** beside List and Grid, remembered per device like them. It is the same map, showing what the page's search and filters find (a collection's, only what it holds). What belongs to a list is put away while it shows: sorting, selecting and the Examples choice. Where maps are turned off, a remembered Map shows as the list.

**Timeline.** An item's page has a **Timeline** card under its connections: its own dates and those of its connections, oldest first, worded from that item ("Signed by Ridley Scott"). It is left out where there is nothing but a single date of the item's own. Where connected items have dates, **Dates of connected items** adds them, read through the connection ("Attended Download Festival"), but only where the connection has none of its own. It is off to begin with and remembered for each item type: a person's gigs belong there, a film's director's birthday does not. With it on, each of those items says what else it is connected to and the values its type shows on cards ("Signed by Tobias Wren · At Harbour Comic Con 2018", then "Top left, silver pen"): up to three names of each kind of connection, then how many more. **Details** ticks which kinds; every one is ticked to begin with, and the choice is remembered for each item type. A connection's own date shows only the values its type shows on connection rows, as it joins only its two items. My items and a collection offer **Timeline** as a fourth view, newest first, showing the dates of what the page's search and filters find; as with the map, what belongs to a list is put away. Dates are listed under their year, or their month inside a year, and are shown only as closely as they are known. The bars above show where the dates are, empty periods included unless there would be too many to press; choosing one goes there, by decade, year and month, with the way back beside it. Items with no date, or without the one kind chosen, are counted at the foot and listed when asked for, never left out silently. There, and in **Explore → Timeline**, **Details** starts with nothing ticked, as a film can have dozens of connections, and offers the kinds the dated items have; what is ticked is said under each item's own dates. **Explore → Timeline** is the same timeline of everything, with its period, date, order and Details in the address, so it can be saved as a view. **Lanes** split a list's or Explore's timeline: by item type, tag, who or what the items are connected to in one way ("Signed by"), a choice, yes/no or text field, or part of a place. A signature is in the lane of the person who signed; an item's own date is in the lane of everyone it is connected to that way, and says "Also under" the others. On a wide screen the lanes sit side by side with a row for each period, so the same moment lines up across them; the busiest come first, up to four, the rest in **Everything else** and those in none in their own lane ("Signed by no one"). **Along time** lays each lane as a band on one time axis instead, for gaps and overlaps across decades: a dot for each decade, year or month with dates, as close as the zoom leaves room to tell apart, bigger for more dates, with the round years marked no closer than the dots. The period bars give way to the bands. Choosing a dot shows that lane's dates in that period below, and choosing it again shows every date. **Lane options** chooses side by side, along time or one at a time, the order (busiest, A to Z, earliest, or the person's own), how many, which lanes (with a search) and whether the last two lanes show. A phone, or one-at-a-time, shows a **Lane** list above the bars: every lane, with each event saying the lanes it is under, or one lane, which the bars and count follow. Lanes are kept in the address and in a saved view.

## 18. Smart Groups

Surface useful groups automatically rather than requiring manual configuration: Recently added, Favourites, Signed items, Items missing information, Items from the 1990s, Most connected and Recently viewed. Explain membership in one line if the name is insufficient.

### 18a. Freshness Definitions

“Recently added” means **30 days**; “Recently viewed” means **7 days**. These are fixed defaults until user configuration is introduced. Use the same values everywhere and describe them in plain language.

## 19. Infinite Scrolling & State Preservation

Load large collections incrementally. Returning from an item in the same tab/session restores scroll position, filters, sort, search and grid/list mode exactly.

**Best match.** A search of three or more characters on the Items page lists the best match first: a name that is what was typed, then one that starts with it, one with a word that does, one that holds it, a description that mentions it, and last anything found some other way (a field value or a connection). The Sort by control then reads "Best match" in place of "Oldest first", since an unsorted search is ranked; choosing any other order is honoured, and clearing the search brings "Oldest first" back. Shorter text is not ranked, because it matches nearly everything. The ranking is the search popup's scale, so the two agree on what a good match is. A name close to the text (a typo: "hobit" for _The Hobbit_) is found too, from four characters, and ranks below every name that holds the text; its row says "Close match for “hobit”" in place of the reason it matched. Lists of collections, item types, connection types, saved fields and recently deleted items find a close name or label the same way, and so does the search popup for those kinds.

**Sharing a view.** The items list and a collection keep search, type, filters and sort in the address, and their Share button (the device's share sheet, else the link copied) sends that address, so the link opens what is on screen. An item's Share sends its own address.

A list always says what it is doing at its foot, through the shared `list-foot` component: the next page loading, the end of the list with its count, or that a page failed with a way to try again. A list never simply stops without a word. The next page starts loading about two and a half screens ahead of the foot, so a steady scroller rarely waits for it, and the foot's state is announced in a polite live region without moving focus (§20a). The end message may carry one of the page's own flavour lines beside the count, in the spirit of §11's first-use lines; failures stay plain.

A list scrolls only when it is the main thing on its page: the items, the collections, the item types. A table, a group of cards, or any screen that holds several lists, pages instead, with the shared foot (`page-nav`): where the page sits in the list ("11–20 of 23 tokens"), Previous and Next, and a plain retry for a page that would not load. Several lists that each scroll would each load pages as the person moves past something else, and a table has no end to scroll to. There is no jump to a page number or to the last page, because the API pages by cursor. A list that fits one page says how many rows it holds and shows no buttons.

Do not share this state across tabs. Direct/deep links have no collection context to reconstruct: return to defaults. Surviving a hard reload is optional.

## 20. Accessibility

Provide semantic HTML, accessible labels/alternative text, full keyboard access, visible focus, screen-reader support, touch-friendly controls and WCAG-appropriate contrast in both themes. Important information always has an icon, label or text as well as colour. Respect reduced motion (§22).

### 20a. Focus Management

| Action                                | Focus destination                                                    |
| ------------------------------------- | -------------------------------------------------------------------- |
| Dialog/sheet opens                    | First focusable element inside; trap focus while open                |
| Dialog/sheet closes, including Escape | Trigger                                                              |
| Item deleted                          | Next item, then previous; if empty, list container or primary action |
| Toast or other non-modal update       | No automatic focus move; announce toasts with `aria-live`            |
| Form succeeds without navigation      | Confirmation or first field when resetting                           |
| Inline edit confirmed                 | Display value replacing the input                                    |
| Bulk selection entered/exited         | First selectable item / Select trigger                               |

Never leave focus on `<body>` or an invisible element. Move focus for user-triggered transitions, not passive count badges or inline updates.

### 20b. Keyboard Shortcuts

Every shortcut has a visible button, link or menu equivalent and a plain-language entry in the `?` overlay. Register only while applicable. Follow the registry implementation in [README.md](README.md#key-patterns).

Bare letters do not fire in fields, contenteditable areas or overlays (dialogs, listboxes, menus). Modified shortcuts such as Cmd/Ctrl+S may explicitly opt in. Escape belongs to the topmost layer and must not trigger an already-handled action. Layout-dependent `?` and `/` allow optional Shift. Abandoned key sequences never swallow typing or block input.

## 21. Visual Design

Keep chrome calm, clean, modern, compact and consistent. On a mouse, controls are 28-32px high with tight gaps and navigation, toolbar and row actions are icon-only with a tooltip and the same accessible name; touch devices show the label beside the icon at 44px. Buttons that commit or cancel a decision (Save, Cancel, Delete, Sign in) and empty-state calls to action keep their text. Let collection images and titles provide visual interest. Avoid excessive gradients, shadows, decorative animation, oversized headings/buttons, cards, badges and dense metadata.

### 21a. Dark Mode

Support light and dark themes through semantic tokens, with no off-system hard-coded colours. Verify contrast and non-colour meaning in each; ensure uploaded images work against either background. Follow system preference by default; a manual Settings override is optional.

## 22. Animation

Use subtle motion to explain state/hierarchy, not decoration or delays for repeat actions.

| Transition                     | Duration   |
| ------------------------------ | ---------- |
| Toggle, checkbox, badge        | 100–150 ms |
| Toast, chip, inline enter/exit | 150–200 ms |
| Panel/sheet                    | 200–250 ms |
| Page/route                     | 250–300 ms |

For reduced motion use transitions of at most **100 ms** or opacity-only fades; image loading may be instant (§7b) and skeleton shimmer reduced or removed (§13a).

### Which way a page change moves

A slide says "a step", a fade says "a peer". A **peer** is anything the navigation lists: the sidebar and bottom-bar destinations (New included), and the two hubs (`navigationPeers()` in `manage-nav.ts`, so a new destination is a peer without anyone remembering to add it).

| Navigation                                                  | Motion                                     |
| ----------------------------------------------------------- | ------------------------------------------ |
| Opening a peer from anywhere, a deeper page included        | Fade                                       |
| Into a detail page (an item, a collection, a source record) | Slide in from the right                    |
| In-page Back or the browser's Back                          | Slide in from the left                     |
| A swipe the browser has already animated                    | None                                       |
| Forward in history                                          | Slide in from the right                    |
| The page rewriting its own address (slug, filters, sort)    | None; it is not a navigation to a new page |
| Reduced motion                                              | None, whatever the above                   |

Desktop and phone move the same way: the slide is short, and the sidebar, header and bottom bar stay still. When the browser has already animated a Back or Forward, as a swipe does, ours is skipped. A page below another uses the shared Back button, not a link to its parent, so it moves as Back does.

## 23. Mobile Interaction Patterns

Prefer bottom sheets, full-screen dialogs/search where appropriate, sticky action bars and bottom navigation. The search popup's **Actions** group lists a few commands (add an item, add a collection, change the theme, show the shortcuts, sign out): short, only those the person may run, below the results, and one that is hard to take back asks first. Every dialog's actions go in a `ResponsiveDialog.Footer`, not a hand-written button row, so the spacing and alignment match. A dialog whose content can be long (a list of results) is `pinned`: its actions, and any credit a source asks for, sit in a `ResponsiveDialog.Footer` that stays at the bottom, in view, while only the `ResponsiveDialog.Body` above scrolls. Use swipes only where useful, avoid tiny dropdown targets and reduce typing/scrolling with suitable pickers and toggles. Layout rules are in §§4–5; native select guidance is in §15.

- **Back closes the top layer.** The system Back gesture closes an open sheet, dialog or image viewer before it leaves the page, and closing one with its own button leaves no extra history entry. In-page "Back" goes to the previous page of the app, or to the parent page when the app was opened straight onto this one; it never leaves Menagerist.
- **Detail pages put their main actions under the thumb.** On a phone, a sticky bar carries the page's actions (Duplicate and Edit; Cancel and Save while editing) instead of leaving them in a header that scrolls away.
- **Pressed and dragged states.** Controls dim while pressed on touch screens, double-tap zoom is off on them, and pulling down at the top of the page does not reload the app mid-edit.
- **Failed loads offer a retry**, which also runs when the connection returns. A session that the server ended says so on the sign-in page, and signing in returns to the page being used.
- **Motion** eases only where it helps, and `prefers-reduced-motion` turns it off everywhere except spinners; skeletons keep their shape but stop pulsing.

## 24. Terminology Reference

Authoritative for UI labels, copy, errors and empty states:

| Internal concept            | User-facing language                                                    |
| --------------------------- | ----------------------------------------------------------------------- |
| Entity / Node / Record      | Item, Person, Place or the specific type                                |
| Relationship / Edge         | Connection                                                              |
| Parent (on an item type)    | Subtype of; parent type, subtype, top-level type (see §9a)              |
| Metadata                    | Details / Information                                                   |
| Schema                      | Suggested fields or category fields; hide implementation terminology    |
| Graph                       | Connections for information; Explore for the advanced destination (§17) |
| Query                       | Search                                                                  |
| CRUD / Foreign key / UUID   | Do not surface                                                          |
| A point in a location field | Place, or Location for the field; position for the raw coordinates      |
| Geocoder / geocoding        | Address lookup; never "geocode"                                         |

**Explore is a place; Connections is information.** Do not use them interchangeably.

## 25. Consistency

Reuse existing treatments for item titles, primary actions, editing, search and navigation. Extend an established pattern before inventing a variant.

## 26. Quick-Reference Checklist (for implementation / review)

- [ ] Collector-facing language; no leaked implementation terms (§24).
- [ ] One primary action; basic use needs no configuration (§3).
- [ ] Appropriate layouts, controls and touch targets across breakpoints (§§4–6, 15, 23).
- [ ] Relevant empty, error, loading and recovery states; consistent confirmation/Undo (§§11–14).
- [ ] Keyboard, focus, screen readers, both themes and reduced motion checked (§§20–22).
- [ ] Feature-specific rules checked: cards/filters, fields, connections or navigation state as applicable.
