# Node designs

Choose **Settings → Eclipse Nova → Appearance → Node design**. The setting works
in classic canvas and Nodes 2.0. Neutral is
the default for new installations; existing saved theme choices are preserved.

| Bundled theme | Background | Default title | Optional group color | Controls |
| --- | --- | --- | --- | --- |
| Jade | RGB 26 (`#1a1a1a`) | RGB 46 (`#2e2e2e`) | RGB 60 (`#3c3c3c`) | Jade accents, purple selection glow |
| Neutral (default) | RGB 58 (`#3a3a3a`) | RGB 78 (`#4e4e4e`) | RGB 80 (`#505050`) | Gray controls, no glow |
| Ocean | RGB 26 (`#1a1a1a`) | RGB 46 (`#2e2e2e`) | RGB 60 (`#3c3c3c`) | Blue accents and glow |
| Amethyst | RGB 26 (`#1a1a1a`) | RGB 46 (`#2e2e2e`) | RGB 60 (`#3c3c3c`) | Purple accents and glow |
| Amber | RGB 26 (`#1a1a1a`) | RGB 46 (`#2e2e2e`) | RGB 60 (`#3c3c3c`) | Warm yellow-gold (`#e8b978`) accents and glow, matching the Eclipse README tour |
| Neutral Jade | RGB 58 (`#3a3a3a`) | RGB 78 (`#4e4e4e`) | RGB 80 (`#505050`) | Jade accents, purple selection glow |
| Neutral Ocean | RGB 58 (`#3a3a3a`) | RGB 78 (`#4e4e4e`) | RGB 80 (`#505050`) | Blue accents and glow |
| Neutral Amethyst | RGB 58 (`#3a3a3a`) | RGB 78 (`#4e4e4e`) | RGB 80 (`#505050`) | Purple accents and glow |
| Neutral Amber | RGB 58 (`#3a3a3a`) | RGB 78 (`#4e4e4e`) | RGB 80 (`#505050`) | Warm yellow-gold accents and glow |

The Neutral color variants use Neutral’s node background and default title
(`#4e4e4e`) with the original palette’s controls and selection styling. All
four packs include the same variants, so Eclipse’s **Link Nova themes**
can select them together. With Eclipse’s **Theme groups** enabled, their
group color is Neutral’s `#505050`.

New nodes use their category’s title color when it is enabled in **Shared template colors**.
Nodes without an enabled category use **Node title**, the gray shown in the table.

The palettes are JSON files in `themes/`. They style panels, searchable menus and editor windows.
Selecting a theme resets Nova node colors throughout the current workflow.
Nodes with native ComfyUI controls keep those controls.

**Recolor manually colored nodes** applies the selected theme immediately and
whenever you open a workflow. Turn it off to keep the applied colors and edit
individual titles and backgrounds again. Save the workflow to keep your changes.

**Theme regular nodes** extends the theme to nodes outside the four packs.
**Theme groups** controls group colors separately. Turning off either of these
two options restores the previous colors for that scope. All three options are
off by default.

**Link Nova themes → Link themes** applies Eclipse Nova’s theme and manual recoloring
preference to installed Eclipse Advanced, Smart Model Loader Nova and SmartLLM Nova.
Edits to the active theme’s title colors also reach linked packs using that theme. The link resumes at startup. **Unlink themes** lets
each pack make its own choices again. Each companion owns its nodes in either mode.

Each pack still saves and applies its own preference through its settings control.
A custom theme must be available under the same filename in every linked pack.
If a pack lacks that theme or cannot save it, Eclipse shows a message and leaves
that pack's selection unchanged. After correcting the problem, click **Reload
themes** in Eclipse to apply the linked selection again.

## Visual examples

The same String Multiline editor is shown in both renderers. The remaining
[visual tour](Visual_Tour.md) uses Amber for its yellow-gold controls.

### Jade in classic canvas

![Jade controls and background on String Multiline in classic canvas](assets/nova-design-jade.png)

### Amber in Nodes 2.0

![Amber controls and background on the same panel in Nodes 2.0](assets/nova-design-amber.png)

### Neutral in Nodes 2.0

![Neutral gray controls and lighter node background without selection glow](assets/nova-design-neutral.png)

## Existing workflows and colors

Choosing a design or clicking **Reset Nova node colors → Apply current theme**
replaces custom Nova titles and backgrounds with the active palette, including
Set/Get nodes and nodes inside subgraphs. This clears earlier manual overrides.
The button applies to Nova. Linked packs handle theme changes through their own settings.

Opening a workflow or clicking **Reload themes** keeps manual colors by default,
including black and saved colors that happen to match a palette. Automatically
themed nodes follow the active design. Node values, connections, collapsed
sections and outputs stay unchanged.

The chosen theme ID is saved as `node_design` in this repo's private `config.json`.
Manual recoloring is saved as `theme_manual_colors`. The other scopes use `theme_regular_nodes` and `theme_groups`.
The optional theme link is saved as `link_nova_themes`.
These preferences take precedence over browser settings at startup and apply across
workflows. Changes are event driven: no file watcher, recurring canvas scan or
per-node theme request.

## Theme files and updates

Bundled palettes are shipped as `.defaults/themes/*.json.example`. Startup copies
each default into the user-owned `themes/` folder once. Existing files are kept
exactly as they are, including custom edits and malformed files. Updates do not
replace a theme or restore a deleted one, even if the bundled default changes.
A newly bundled filename can be installed once without restoring older deletions.

The extraction record is `.theme-defaults.json` in this repository. Theme reloads
only read files. To restore a removed palette, copy its `.json.example` from
`.defaults/themes/` into `themes/` and remove the `.example` suffix yourself.

## Create or edit a theme

Open **Settings → Eclipse Nova → Appearance → Theme editor → Edit themes**.
All sections start collapsed. Choose a theme such as Jade and expand the section you want to edit. The panel includes all
template colors, opacity, shadow layers, pill radius and native control color
scheme. Color fields have both a picker and an exact hex value. The preview
updates as you edit; your nodes change when you save.

- **Save** updates the selected theme and applies it. Edits are written to
  `themes/custom/<theme-id>.json`, preserving the original file in `themes/`
  and the bundled defaults.
- **Save As…** creates and selects a separate theme with its own name and ID.
  Existing IDs cannot be overwritten through Save As.
- **Revert edits** restores the values loaded in the editor. Closing or switching
  themes with unsaved changes lets you keep editing or discard the draft.

In **Shared template colors**, enable **Include loader title**, choose **Loader title** and
click **Save theme**. New loaders and loaders already using automatic titles pick up
that color. A node under **Image/Loaders** uses the Loader setting. Uncheck it to
use the general **Node title**. **Theme regular nodes** extends this to ComfyUI’s built-in loaders.

In **Eclipse Nova → Set-Get**, Mode Bridge Set and Mode Bridge Get use **Bridge title**.
Set, Get, Get First and Get All Active use **Pipe title**.

With **Link Nova themes** enabled, **Timeline title**, **Scene title** and **Audio title**
control the respective Eclipse Advanced menus independently. Timeline and caption
I/O nodes use **Pipe title**. Clearing a category checkbox uses **Node title**.
Click **Apply current theme** to replace manual node colors as well.

If a theme is edited elsewhere while the panel is open, Save reports
the conflict instead of replacing the newer file. Reopen the editor to load it,
or use Save As to keep your draft separately.

You can also edit JSON files directly:

1. Copy `themes/jade.json` (or another bundled theme) to
   **`themes/custom/my-theme.json`** in this repo.
2. Change `label`, the colors under `node`, and the values under `tokens`.
   Keep the complete structure and `version: 1`.
3. Click **Reload theme files → Reload themes** in this pack's Appearance
   settings. Select your theme under **Node design**.
4. After editing the selected JSON file again, use **Reload themes** to apply it.

The filename without `.json` is the saved ID. Use lowercase letters, digits,
hyphens and underscores, with at most 64 characters. `label` is the displayed
name. You can edit a theme directly in `themes/` or override it in `themes/custom/`
with its original filename; for example, `custom/jade.json` overrides
`themes/jade.json`. The whole `themes/` folder is ignored by Git. Reads never
rewrite theme files.

The same complete JSON format works in Eclipse Nova, Eclipse Advanced, SML2 and SmartLLM Nova.
Copy a theme into each repo where you want it available, then select it separately
or enable **Link Nova themes**. Theme files remain local to each pack.

## Editable fields

| Field | Purpose |
| --- | --- |
| `node.background` | Node body and panel/dialog surface |
| `node.title` | Default automatic title color |
| `node.routing_background` | Shared template field for routing backgrounds |
| `node.category_titles` | Automatic titles for enabled categories, using the most specific matching menu category or the Mode Bridge role |
| `tokens.accent` | Main control accent |
| `tokens.control-*` | Button backgrounds and borders |
| `tokens.input-*`, `tokens.select-*` | Text fields and selectors |
| `tokens.bar-*`, `tokens.pill-*`, `tokens.selected-*` | Mode bars and selected options |
| `tokens.menu-*`, `tokens.dialog-*`, `tokens.backdrop` | Menus, dialogs and shadows |
| `tokens.text`, `muted`, `label`, `error`, `warning`, `success`, `danger` | Text and status colors |
| `tokens.row-bg`, `divider`, `option-bg`, `ratio-bg`, `muted-accent` | Rows, separators and secondary accents |
| `tokens.color-scheme` | `dark` or `light` for native controls inside panels |

Node colors require six-digit hex values, such as `#243544`. Color tokens accept
hex colors with optional alpha (`#00ffcc55`) or `transparent`. `pill-radius` accepts
`0` or a pixel value. Shadow tokens accept `none` or up to four comma-separated
shadows, each with three nonnegative pixel lengths and a hex color, such as
`0 0 10px #975bff99`. Arbitrary CSS and URLs are not accepted.

Optional group colors are derived from `node.background`, interpolating each
channel between the body/group pairs 26→60 and 58→80.

Malformed, oversized or unsupported files are skipped with a visible message;
valid themes remain available. If the selected file is missing or invalid, Neutral
is shown temporarily without overwriting the saved selection. Restore the file
and reload, or explicitly choose another theme. A malformed custom override
leaves the bundled version available.
