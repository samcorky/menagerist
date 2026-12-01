// Whether the keyboard shortcuts help is open, shared so the `?` key and the search popup's
// "Show keyboard shortcuts" action open the same dialog.
class ShortcutsHelpController {
	open = $state(false);

	show() {
		this.open = true;
	}
}

export const shortcutsHelp = new ShortcutsHelpController();
