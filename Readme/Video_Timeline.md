# Video Timeline

Open `Unified_Video_Timeline_Nova.4.json` in ComfyUI to follow this guide. The workflow has a separate Civitai page. [Workflow release page](https://civitai.red/models/3061803/lipsync-minimax-h3-wan-infinitetalk-h3-native-tfl2va-ref2va)

Choose the render path in **Video Timeline Planner** and the duration mode in **Video Timeline Duration**. The planner report gives the retained frame count, duration and number of render parts before sampling.

| Render path | Timing and guidance |
| --- | --- |
| Native H3 | 24 FPS. Supports text only, first-frame, first-and-last and active-reference guidance. H3 can generate its own audio. |
| H3 lip-sync | 24 FPS. Uses a reference image and vocal guide. First-and-last bridges into the next scene. Active reference reuses the current image on a capacity split. |
| WAN InfiniteTalk | 25 FPS. The first loop task renders the opening. Each extension uses the preceding motion frames and the corresponding position in the vocal track. The default context is 81 frames and the overlap is 9. |

Select the preset yourself on **Shared video model loader**. The usual choices are `MiniMaxH3_TFL2VA` for Native H3, `MiniMaxH3_LipSync` for H3 lip-sync and `Wan_Lipsync` for WAN InfiniteTalk. For an existing run, use **Preview run report** to look up the preset you used. To change optional H3 LoRAs, use **H3 LoRA stack**. WAN has its own InfiniteTalk patch and speech encoder. MiniMax Music 3 and YuE2 each keep a loader in their music group.

## Reference images at scene cuts

Enable the pictures in **Load Image Timeline** in the order you want to use them. In **Video Timeline Planner**, **image_assignment** selects the picture for each scene. **guidance** controls how the generator uses it.

| Image assignment | Example with three enabled pictures |
| --- | --- |
| Per source clip | Each source video keeps its picture across its cuts. With stills alone and empty cut times, each picture keeps all the story prompts written for it. Two prompts per picture gives 1, 1, 2, 2, 3, 3. |
| In order at scene cuts | Scenes begin with 1, 2, 3, 3, 3. The last picture stays selected for the remaining scenes. |
| Cycle at scene cuts | Scenes begin with 1, 2, 3, 1, 2, 3. |
| Equal time at scene cuts | The planner aims for one third of the total duration per picture. Each change uses the nearest available cut that leaves a scene for each remaining picture. An exact tie uses the earlier cut. |

The cut-based choices use the existing scene boundaries. A source video with no cuts stays one scene. With fewer scenes than pictures, equal-time assignment uses the first pictures in order. Render-capacity splits and warmup frames stay within the same scene.

With one shot per still, an empty cut list and **Audio track length**, the planner gives each image an equal share of the song. **Automatic shot timing** sets when the next shot starts. **Even spacing** keeps the original targets. **Activity resumes** holds the outgoing image through a nearby quiet gap and switches on the first video frame at or after sustained sound returns. **Silence starts** switches at the beginning of the gap. **Quiet-gap search (s)** defaults to 1.5 seconds on each side of a target. The selected edge must fall within this window. A qualifying gap needs 0.5 seconds of low activity followed by 0.2 seconds of sustained activity. For **Silence starts**, that return can occur later in the track. If no gap qualifies, the switch stays at its original frame. Manual cuts and reference-video timing take priority.

Connect an aligned vocal stem to the planner’s optional **Activity audio** to time shots to pauses in singing. In Nova.4, enable **LS vocal isolation** to supply that stem. **Conditioning track** and **Final soundtrack** can both keep the full mix. When the activity input is empty, the two lip-sync paths use **Conditioning track**. Native H3 uses its final soundtrack, falling back to **Duration track**. The planner and saved-run reports list the resolved switch times and how many matched a gap.

Choose **First frame** to start each scene with its assigned picture. For either H3 path, **First and last** with **Cycle at scene cuts** guides successive scenes from 1→2, 2→3, 3→1 and repeats, including the final scene. **In order at scene cuts** gives 1→2, 2→3, then 3→3. Equal-time guidance targets the next scene's assigned picture and holds the final picture at the end. WAN InfiniteTalk takes one reference per scene. The planner report and **Preview run report** show the picture numbers in scene order. Use **New run** to apply a different assignment to a completed video.

## Duration and audio

| Duration source | What the seconds control means |
| --- | --- |
| Source clip lengths | The loaded video's clip lengths determine the duration. |
| Audio track length | The selected duration track determines the duration. |
| Seconds per clip | Keep up to the entered duration from the beginning of each trimmed reference clip. At 15 seconds, clips lasting 8 and 25 seconds contribute 8 and 15 seconds. Without video, use the entered duration for each planned clip. |
| Total seconds | Keep the first entered number of seconds of the joined reference playlist. With the same clips and a 15-second limit, use 8 seconds of the first and 7 of the second. Without video, use the entered duration for the whole plan. |

Set the mode and **seconds** on **Video Timeline Duration**. In either numeric mode, `-1` keeps all available reference footage. Load Video applies the range before cut detection, scene sampling and embedded-audio extraction. A cut at the endpoint belongs to the excluded footage. A scene crossing the endpoint is described using only its retained frames. Start a **New run** with **Live analysis** to generate descriptions for a changed range.

Under **Conditioning audio and final Sound**, select the duration track, vocal guide and soundtrack independently. With **Recording or video**, these switches determine which recording they use.

| Enabled in Optional sources + analysis | Recording used |
| --- | --- |
| YuE2 alone | The YuE2 song |
| MiniMax Music 3 alone | The MiniMax Music 3 song |
| Audio override with **Selected file** | The selected file and its trim, including when a music group is enabled |
| Audio override with **Auto** | The enabled generator's song when available, otherwise the selected file. The second Load Audio node applies the shared trim. |
| Only Reference video | The video's embedded, unmuted audio |

Enable one music generator at a time. Its song works with **Audio override** switched off. If both generators are enabled, the video takes YuE2 first and both music groups can still render their songs.

H3 lip-sync uses the selected recording for its audio guide, and WAN InfiniteTalk passes it to the speech encoder. Both export the selected final soundtrack. Native H3 uses the selected recording as its final soundtrack and generates motion from its visual conditioning.

**Source clip lengths** keeps the video's timing when you replace its audio. **Audio track length** follows the duration track. To use the clip's own audio for lip-sync while exporting another recording, choose **Reference video** in **Conditioning track**. A short vocal guide is padded with silence. A short soundtrack repeats to fit. Select **None** for the final soundtrack to keep native H3's generated audio or produce silent lip-sync video.

**Skip tail frames** defaults to zero and preserves the planned duration. A positive value drops the last technical continuation if its retained length is at or below the threshold. An explicit final scene is always kept. For example, with WAN's 81-frame context, an 82-frame single scene keeps all 82 frames at zero and keeps 81 at a threshold of one.

## Scenes and prompts

On a **New run**, the planner uses the first active source from the following list.

1. **Live analysis** reads the enabled reference video and supplies the measured cut times, opening direction and later scene directions.
2. **Story prompts** sends each nonempty line from **Wildcard Processor · scene 1 onward** to **Write H3 story clips** as a brief. Select **MiniMax H3 Story**. With a vision model, connect **Get_IMAGE_BATCH_H3** to the writer's **images** socket to include the pictured people, clothing and setting. To apply one brief separately to each still, use **Frames** in the writer's **Mode** bar, expand **Image handling**, and set **Together: Off**. An image can also supply the starting point for a story when the brief is empty. **Story clips** set to `1` writes one prompt per story, `0` lets the model choose, and a larger count gives that many consecutive clips per story.
3. **Manual scenes** use the same wildcard editor with both switches off. Enter one direction per nonempty line, starting with scene 1. In **Fixed** mode edit **Result**. In **Populate** mode edit **Prompt**.

For story or manual directions, enter cut times in seconds on the reference video's clock when connected, or on the output clock otherwise. For a three-beat Native H3 story, choose **First frame**, turn **Reference video** off and use at most one still. Enter one brief, set **Story clips** to `3`, leave cut times blank and choose **Seconds per clip**. At four seconds per clip the plan covers twelve seconds. Choose **Separate at cuts** and **Continue shot** to carry the action between the three scenes.

For a story per picture, give the writer and planner the same ordered stills. Choose **Per source clip** and leave cut times empty. With three pictures and **Story clips** set to `2`, **Seconds per clip** set to `10` gives six ten-second scenes. **Total seconds** set to `30` gives six five-second scenes. An automatic story count can give each picture a different number of scenes. A plain list of manual prompts divides evenly among the pictures. For Native H3, **Active reference** keeps the assigned still available during each render. **Continue shot** carries motion across renders, including when the picture changes. Set an outgoing scene's transition to **Cut** when the next picture should start fresh.

After planning, **Optional Smart LM · describe each scene** can expand each selected direction using its assigned still when available. Set **Story clips** to **1** here. With **MiniMax H3 I2VA Timeline**, **Frames** and **Together: Off**, three planned stills give three descriptions even if every scene direction is blank. You can also give each still its own text direction. For directions alone, use **MiniMax H3 T2VA Timeline**. Leave the writer off to send the manual, story or analyzed directions directly to prompt assembly.

Enter the shared instruction in **Global direction for every scene**. For a Native H3 story prompt beginning with `integrated_multimodal_description: [Shot 1]`, **Apply global direction to every scene** keeps that opening and places the global direction immediately before the action. A single shot written in plain prose stays in prose. Soundscape and music follow the visuals. When a prompt contains several shots, the global direction opens the first shot and later shots retain their cues. For H3 lip-sync, singing and lip-sync directions belong in the visual description and `overall_soundscape` starts at `N/A` because the run uses the supplied audio.

On **Video Timeline Generation Prompts**, connect an optional **sound_description** for Native H3. Plain text describes the soundscape. To set ambience and score independently, enter `overall_soundscape:` and `non_diegetic_music:` on separate lines. Each filled field replaces the matching scene or writer field. A blank input keeps the scene audio, and an explicit `N/A` clears that section. The final prompt puts visual directions first, then soundscape, then music. Review and saved-run editing use that assembled text. To hear H3's generated audio, select **None** for the final soundtrack.

**H3 shot mode** on **Video Timeline Planner** controls how Native H3 and H3 lip-sync render those directions.

- **Separate at cuts** is the default. Each cut starts a new render part on its planned frame. Choose this when a cut must land on a particular frame or you want to regenerate a short shot independently.
- **Group timed shots** combines consecutive shots with the same assigned image. Set **Max group duration (s)** to the most visible footage you want in one H3 render. The default is 15 seconds. You can enter fractional values such as 3.75 seconds (90 frames). The planner numbers the shots and gives later shots cut times on that render's clock, for example `[Shot 2] At 00:01.208, the shot cuts.` H3 interprets these cues, so an internal cut can move or be missed. A change of image, a source playlist join, or a shot that would exceed the available frames starts another group at a cut. A single shot longer than the limit continues across renders with the same direction. The planner rounds the limit down to whole frames at 24 FPS. Hidden warmup, an end guide and H3 padding use render capacity separately. H3 samples at least 124 frames and trims each part to its planned visible length.

With a 362-frame capacity, zero opening warmup and one reference image, 15 seconds at 24 FPS can fit in one part. H3 renders 362 frames and the timeline keeps 360. The optional writer still receives each original shot separately. The planner combines its descriptions and applies the global direction once per grouped prompt. In H3 lip-sync, the global direction opens the first shot. Each performance shot cues visible articulation to audible syllables and resting lips during vocal pauses. An analyzed black screen keeps its visual direction. Long generated motion descriptions keep the opening shot size, recorded camera angle and movement alongside the main action or pose. For example, one shot can open wide at a high angle, zoom to a close-up and show the subject raising a hand. Loading saved scene analysis restores the camera details it already contains. Manual shot directions and final prompt edits keep their wording. WAN InfiniteTalk uses its own scene transitions.

**Final generation prompts** shows one item per separate scene or H3 shot group. Enable its pause control to edit a shot's text within that item before sampling. The run saves the reviewed text, including line breaks. Replacing a saved part regenerates every shot in that part. A capacity split within a long single shot keeps its prompt and source image.

For native H3 **First and last**, the end picture guides the last retained frame of the scene. A technical continuation reads its motion guide from the preceding part. H3 lip-sync places its end guide immediately after the retained frames so the next scene starts on the cut. Native H3 passes its sampled video and audio latents through **Eclipse KSampler Advanced** with **Decode** off, so each stream reaches its own decoder.

## Transitions between scenes

**Video Transition to Next** sits beside the planner in **Video timeline · Transition · Shared planning and audio** and controls the boundary after an authored scene. **After scene** `0` sets the default. To change only the transition from scene 2 to scene 3, duplicate the node, connect the first node to the copy's **previous** input, set **After scene** to `2`, and connect the copy to the planner. These controls also work with text-only Native H3.

- **Shot** defaults to **Cut**. **Continue shot** gives grouped H3 prompts a timed change of action in the same shot. Across separate renders it uses up to 22 retained motion frames when guidance permits. **Active reference** keeps the incoming picture alongside the motion guide. **First and last** can carry motion from an A→B clip into a B→C clip while keeping B on the incoming first frame and C as its endpoint. A switch to a different **First frame** starts from the newly assigned picture.
- **Previous prompt influence (%)** defaults to `0`. For example, `25` uses 25% of the previous reviewed prompt and 75% of the incoming reviewed prompt for the first incoming render. Later parts use their own prompt at full strength. At `100`, the previous direction supplies all of the text conditioning. Each blend reads the actual edited text from the prior part. A weighted scene gets its own render even in **Group timed shots**.
- **Reset influence on source change** gives the first shot of each newly assigned picture or reference video clip 100% of its own prompt. With three shots per picture and 20% influence, the six shots receive 0%, 20%, 20%, 0%, 20% and 20% previous prompt. The planner report marks each reset. This switch defaults to off. A numbered transition uses its own switch. **Continue shot** and picture effects can still carry motion and blend frames across the boundary.
- **Picture transition** and **Picture transition seconds** select a cut, fade, dissolve, wipe or another listed effect. The effect is centered on the cut and shortened to fit the adjacent scenes. When the assigned image changes, **Blend to next** on the outgoing **Load Image Timeline** slot supplies the picture effect. **Inherit** uses the default, and a numbered scene override takes priority over the image slot.
- **Picture transitions at** defaults to **Every scene boundary**. **Source changes only** places the effect where the assigned image changes or another input video clip begins. For images A, A, B, B the only effect is between parts 2 and 3. The assembled preview and export blend the edges once both sides exist. At 24 fps a half-second effect spans six frames on each side.
- Choose **Shot → Continue within source** to carry motion between parts using the same source and start a fresh H3 shot at a source change. It pairs with **Source changes only** when the incoming picture should appear at the crossfade. **Continue shot** can carry the previous subject past that boundary.

For **Native H3** with **Final soundtrack → None**, connect the H3 **audio_vae** and the preceding video to **Video Timeline Native Conditioning**. Whenever the node carries motion into a new render, it also uses up to the last 0.75 seconds of retained generated sound to guide the next part. This includes render splits inside a long shot and compatible **Continue shot** transitions. Short histories use the available sound. A scene that starts a separate render with **Cut** starts a fresh audio take. Resuming a saved run reads the sound from its retained parts. For a score that must land on specific beats throughout the video, choose a full-length recording as the final soundtrack.

H3 lip-sync follows the cuts and playlist joins of an edited reference video. Across those boundaries it uses the full incoming prompt and its normal visual guides. WAN uses its existing motion and prompt handling. Both paths accept picture effects, with the vocal guide, soundtrack and output duration on their original clocks.

The planner and saved-run reports list the resolved transitions. Preview and export apply picture effects to the assembled frames. Stored parts retain their original pixels for continuation, replacement and resume. Reloading a run or backup restores its resolved settings.

## Lyric captions

Use **Lyric transcript and corrections** to transcribe the recording, isolate vocals or enter wording and full-song timing corrections. Both lyric groups can use those inputs. Each has its own switch and appearance controls.

- In **Black lyric timing test**, enable **Timing preview** and press **Play** on **Preview black lyric test**. It plays the captions over black for the selected recording or saved excerpt. You can adjust the corrections and replay this node on its own.
- In **Final lyric overlay**, enable **Final lyric overlay** to caption the generated, loaded or upscaled footage on export. The black preview can stay off.

## Saved runs

Select **Disk** and **Keep in output** to reopen a run after restarting ComfyUI. **Parts per queue** limits how many new parts are rendered per submission. **Stop after current part** saves the completed part.

Click **Refresh runs** in **Load Video Run**, choose the run or a backup, then click **Preview run report**. The report shows the saved video task, loader preset and model filename before you queue anything. New persistent runs record the selection when queued. Older runs use their archived workflow and prompt when available. Missing details appear as **Not recorded**. Choose the preset on **Shared video model loader** before resuming or regenerating a part. Select **Resume saved run** to continue from the next part, or set **Restart part** to regenerate from a specific 1-based part number.

On **New run**, **Part Prompt Editor** clears the previous run and follows the current render part once the plan is ready. **Reset editor** clears the displayed prompts and pending edits.

For a one-part change, choose **Update selected run** and the part number. Read the saved prompts in **Part Prompt Editor**, enable the edit and queue. The other parts keep their saved media. **Load Video Run → Backup** opens the version from before the update. The original three workflows continue to use their serialized Nova node IDs. Their superseded planners and helpers appear under **🌒 Eclipse Nova / Legacy**.
