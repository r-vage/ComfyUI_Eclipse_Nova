# Image Preview and Show Any Stop

![Image Preview showing the actual sample image inside a resizable review panel](assets/nova-image-preview.png)

**Show Any Stop** displays values as text. **Image Preview** displays images and
masks. Both provide a resizable preview in standard canvas and Nodes 2.0.
**Play (▶)** on either node queues the node and its required upstream inputs.
It also works inside subgraphs.

## Show Any Stop

The four buttons share one always-visible row.

- Enable **⏸ Pause** before queueing to inspect the incoming value while the run waits. Pause defaults off. Previously saved workflows with **Stop** enabled open with Pause enabled.
- Click **▶ Continue** to pass the original values downstream in the same run. ComfyUI can reuse the approval on a later queue with unchanged inputs.
- Click **■ Cancel run** to end the waiting run. Other queued jobs keep their place. ComfyUI’s interrupt button also works.
- Click **▶ Play** at the right to queue a new run through this node. When a run is waiting here, **Continue** resumes it.

Connect any value to **anything**. The read-only text area displays strings,
numbers, lists, dictionaries and tensor information. Multiple input values are
separated by blank lines. Select and copy text as usual; long results scroll.

The output preserves the original values and their list order. It does not
convert the forwarded data into display strings. Image tensors are displayed as
text here; use the image preview to see their pixels.

## Image Preview

Connect an IMAGE or MASK to **image | mask**. Masks display as grayscale: 0 is
black, 1 is white, and intermediate values remain gray. The output socket follows
the connected type, forwarding images as IMAGE and masks as MASK.

Its collapsible **Mode** bar holds **Play** and the **Stop** toggle. Stop defaults
off. Enable it to interrupt after displaying a changed image. Queue again with
the same inputs to continue from ComfyUI’s cached result.

A single frame fills the available preview area
while keeping its aspect ratio. Multiple frames appear in the existing adaptive
grid. Click a thumbnail to inspect a frame, use left/right arrows to navigate,
and use the close control to return to the grid. Double-click also switches
between the grid and single-frame view.

Resize the node to resize its preview. Receiving another image keeps the chosen
node dimensions. Preview PNGs use ComfyUI's temporary directory and metadata
settings. The output preserves original batches, list order, mixed frame sizes,
image alpha and mask values; previewing does not resize, flatten or convert the
forwarded data. Both image and mask batches support the same grid and Stop controls.

## Workflow state and subgraphs

The workflow saves each node’s Pause or Stop setting and the Image Preview bar’s
expanded state. Cloned nodes keep independent settings. Reopening a workflow
in the same browser session reconnects Show Any Stop to its waiting run.

Inside a subgraph, use the subgraph's **DOM previews** menu to expose the text or
image preview on its parent node, as with the existing DOM display nodes.
