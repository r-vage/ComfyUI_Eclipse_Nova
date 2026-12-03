# MiniMax H3 native clips

Choose **Native H3** in **Video Timeline Planner**. Supply the global direction, scene prompts and optional reference images or video. **Video Timeline Duration** sets the scene clock. **H3 Image Inputs** can flatten a list of images for description. **Scene Source Boundaries** restores joins in a source playlist after scene detection. [Timing, image assignment and prompt review](Video_Timeline.md)

## Conditioning and assembly

1. Connect the reviewed timeline to **Video Loop Start**. Pass its plan, part index, assigned images and reference mode to **Video Timeline Native Conditioning**. Connect its previous video to the conditioner’s `previous` input for parts that continue the same shot. The optional native H3 audio VAE carries generated sound across motion-guided joins.
2. Sample its conditioning and latent, then decode video and generated audio. Feed both streams to **Append Video Clip**. Connect the conditioner’s `crop_start` and `keep_frames` outputs to the matching inputs.
3. Connect the previous loop video to `previous`. For an external soundtrack, connect the full selected recording to `soundtrack`. Pass the resulting VIDEO back to the loop and use it for preview or export.

**Append Video Clip** keeps exactly `keep_frames` after the optional leading crop. At the native 24 FPS, cropping 12 frames also skips the first half-second of decoded clip audio. A full soundtrack starts at time zero of the assembled video. An omitted `crop_start` defaults to zero. The serialized ID is `Append Video Clip_v2 [Eclipse Nova]`.

## Storage and saved runs

Connect **Video Run Storage** to choose temporary disk, persistent output or CPU
RAM. Persistent mode saves ordered clips and a `run.json` for **Load Video Run**,
including a selected master soundtrack when supplied. RAM mode shares decoded
parts across loop iterations without clip-cache files. Preview Video returns the
original accumulated VIDEO; its viewing copy does not replace the loop state.
See [frame storage and saved runs](Frame_Timeline.md#ram-disk-and-saved-runs) for
the controls, loading and lifetime rules. These modes also support lip-sync
frame timelines through Decode and Append Timeline.

For a stopped run or a replacement from part N onward, select **Resume saved run**
in Video Run Storage. **Video Loop Start** restores the saved inputs and supplies
the absolute index to conditioning and Video Part Seed. Limit **parts_per_queue**
or use **Stop after current part** to review the accumulated result. Change the
render seed before the next queue to vary replacement clips while retaining the
earlier saved parts. See
[resume controls](Frame_Timeline.md#resume-or-replace-the-remaining-parts).

To regenerate one saved clip while keeping the ending, choose **Update selected
run** and set **Restart part** to its one-based number. The loop renders
one clip, reuses every other saved clip and keeps the same folder selected.
Retained clips keep their generated audio;
an external master soundtrack stays unchanged.

Use **Update selected run** with **Disk + Keep in output** to keep the same folder
selected across corrections. Each successful replacement backs up the previous
version. Load Video Run can preview a selected backup or restore it, including its
saved prompts and generated clip audio. Restore preserves the displaced version
as another backup. See [update and restore](Loops.md#update-the-same-run-and-restore-a-backup).
