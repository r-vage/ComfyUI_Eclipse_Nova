# String Multiline

![String Multiline with the String List selector and preview above Text and Result](assets/nova-multiline.png)

**String Multiline [Eclipse Nova]** is the text editor under
**🌒 Eclipse Nova → Text**. Click **String** in the Options bar to switch to
**String List**. Click again to return to **String**. The same `string` socket
feeds all connected nodes, and the workflow remembers your choice.

When opening a workflow with two older outputs, Nova keeps every connection.
Wiring only the list output selects **String List**. Wiring only the string
output selects **String**. When both were wired, both branches receive the
same value. Nova keeps any saved mode and otherwise chooses **String**.
Save the workflow to keep the updated wiring on disk.

To skip this editor when loading a saved video run, connect the optional `run_after` input to a **Video Run Gate** in Eclipse Advanced. Connect **Video Run Storage → prepare** to the gate’s **generate** input. Leave the gate’s value empty. An enabled gate leaves the text unchanged. A blocked gate skips execution, including the preview and Stop action.

Resize the node to set the available editing space. When both fields are visible,
Text and Result share that space. Their lower-right handles adjust the split
without enlarging the node. Hiding or collapsing Result lets Text fill the space.
Reopening Result restores the split, which also survives queueing, workflow reloads
and renderer changes. Long text scrolls inside its field without changing the
node's dimensions. **Wrap** changes how long lines display without inserting
line breaks or changing the output. Collapse Options to keep
the toolbar small. Wrapping, disclosure and node size are saved with the workflow.
The editor uses the selected Eclipse Nova design in standard canvas and Nodes 2.0.

**Preview** shows a collapsible, read-only Result section. With no input
connection, ordinary text updates immediately. A connected `input_string` is
resolved when the workflow runs. Result shows the combined input and editor text,
or the filtered prompt when Filter is enabled. In either mode the preview shows
the complete text before splitting it into lines. Multiple mapped results appear on
separate lines. Preview and the last executed result are saved with the workflow.

**Stop** interrupts the current workflow after this node produces its output.
Queue again without changing the inputs to continue downstream using ComfyUI's
cached result. Changed text, settings or upstream inputs stop again on execution.
clearing the execution cache also requires a new run. Stop works independently of
Preview. Both switches default off.

**Play (▶)** on the right of Options runs this node and its required upstream
inputs once. It enables Preview and opens Result. Downstream nodes are not
requested, so Stop can stay off. The existing **Stop (■)** toggle sits beside
Play and keeps its normal-queue behavior. Play leaves it unchanged. Collapsing
Options hides Stop and shows its state in the summary, while Play remains
accessible, including inside subgraphs.

Partial runs advance seeds and automatic choices only on their requested branch.
Other Nova nodes retain their values. This also applies to ComfyUI's selected-node
Run command. Any enabled Stop upstream still applies during execution.

**Filter** defaults off. The optional `input_string` supplies a prefix.

| Output mode | What the `string` socket sends |
| --- | --- |
| **String** | The complete text, retaining whitespace, blank lines and line endings. A connected prefix appears once, with a separating space when both inputs contain text. |
| **String List** | One item per nonblank line in the original order, including duplicates. Each line and the optional prefix are trimmed. The prefix is added to each item. |

For example, entering `first` and `second` on separate lines with a connected
prefix of `portrait` produces `portrait first\nsecond` as the full string and
`["portrait first", "portrait second"]` as the list.

An empty editor with a prefix returns that prefix. With neither text nor a
prefix, either mode sends one empty string so downstream nodes can still run.
With Filter off, no wildcard expansion, underscore conversion or prompt cleanup is applied.
Use [Wildcard Processor](Wildcard_Processor.md) when expansion is wanted.

Enable **Filter** in Options to use the editor as removal patterns for the prompt
connected to `input_string`. Separate patterns with commas or newlines. Matching
ignores case and treats spaces and underscores as equivalent. Each `*` matches
exactly one word. For example, `*hair` matches
`long hair` or `long_hair`, while `**hair` matches `very long hair`. Tag prompts
lose whole matching tags. Prose loses matching words or phrases with punctuation
cleanup. Escaped and unescaped parentheses match equivalently.

Filtering runs before the output mode is applied. **String** sends the complete
filtered prompt. **String List** sends its trimmed nonblank lines. An empty pattern field passes
the source through unchanged. A missing source or fully removed prompt returns
one empty string. Turning Filter off retains the editor text and restores normal
text/prefix behavior. The Filter selection is saved with the workflow and shown
in the collapsed Options summary.

Either mode can feed Wildcard Processor's `substitutions` input. Enter quoted
assignments such as `SUBJECT:"a traveler"` and `PLACE:"forest"` on separate lines
or comma-separated on one line. The processor combines every assignment into one
substitution set before expanding the prompt. Keep Filter off when composing
these assignments.
