# Changelog

## Unreleased

- The .exe build (build_exe.bat) is now a folder, dist\DeskNote, with the note-and-pin icon; it opens in about 2 seconds, where a single file took about 12. Uninstall removes the whole folder, and keeps any other file you put in it
- The .exe folder includes "Read me first.txt": how to install, use, update and uninstall it
- Bulleted and numbered lists: the •≡ and 1≡ buttons on the FORMAT row, or type "- " or "1. " at the start of a line; Enter continues the list, Enter on an empty item ends it, Tab and Shift+Tab move a level (sub-items are a, b, c), numbers count again when items are added or removed, and a long item wraps under its own words
- The edit button's pencil points the way a right hand holds it
- Make wallpaper ("This note & app" tab): a desktop picture with cards to sort notes on. Choose 2 to 6 columns and 1 to 3 rows, name each card (Thai works), give a card its own header and background colour, pick a colour and pattern or one of the four themes, and leave room for desktop icons; save setups under your own names. Save picture writes a PNG at screen size, which you set as your background; DeskNote does not change it
- Note groups: right-click a note and choose Group; a translucent tab at the right screen edge opens and closes each group, and a closed group's notes are off the screen until you open it
- Two styles for that tab, chosen by right-clicking it or on the "This note & app" tab: one small tab with a list, or a tab per group; drag the tab up or down to move it
- Fixed: English fonts that also have Thai letters (Playpen Sans Thai, the TH and MN fonts and others) were treated as having none; Thai now uses the same font, and Text & Thai says the Thai font and Size % are not used
- Removing a note with no header, no text and no picture of yours no longer asks, and does not put it in Trash
- Optional "DeskNote" entry, with a pinned-note icon, in the right-click New menu (turn it on in Backup & startup); the note appears where you clicked
- The date added is shorter ("Added 3 Dec") and sits at the bottom beside "Saved", so the header has more room; point at it for the full date and time (a collapsed note shows it on its top bar)
- Edit is at the bottom right of the writing area and a new ＋ (new note) button at the bottom left, both shown under the mouse; "New note" is also in the right-click menu
- The mouse shows four arrows over the parts of the top bar that move the note
- A ✕ button at the top right of each note removes it (it asks first, with No preselected, and the note goes to Trash); Settings moved to the top left, and Remove left the edit toolbar
- Look tab: plain color, theme and picture are one "Background" group with a button showing which is in use; options that do not apply are greyed out, and your last picture comes back with its writing area
- Note settings redesigned: coloured tabs with icons, pictures on the buttons and in the instructions, and a percentage under the Frame width and Opacity sliders
- Choose the default English and Thai fonts and sizes for new notes (Text & Thai tab), with a preview; the English font and size of a note can be set there too
- "My picture" is now "Use my picture", grouped with Crop; "Writing area" is now "Set the writing area"; no more "…" on buttons and menu items
- "Changes are saved automatically" is shown beside Done; Close in Backup & startup is now Done; "Use whole picture" is now "Select whole picture"
- Fixed: a Thai size typed into its box was lost unless you pressed Enter
- Fixed: confirmation and warning popups could open behind the Note settings window
- Quit DeskNote and Restart are on the "This note & app" settings tab, and Quit is also in each note's right-click menu
- "App & uninstall" is now "Backup & startup", with Uninstall as a small link at the bottom
- Fixed: the font popup and Trash window could be shrunk until their buttons disappeared
- Fixed: text added to a formatted note now keeps the formatting of the text before it
- New notes no longer follow the last font you chose; they use the defaults above
- Changing Font or Size with nothing selected now also replaces fonts or sizes set on individual words

## 2026.12

First version in this repository.

- Translucent desktop notes, hidden from the taskbar and Alt+Tab
- Multiple notes, view and edit modes, per-word formatting, checkboxes, links
- Themes and picture backgrounds with cropping and frame fitting
- Right-click menu, duplicate, paste with formatting between notes
- Trash (30 days), backup, startup toggle, uninstall
- Single instance: a second launch offers to close the running copy
