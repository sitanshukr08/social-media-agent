## Optional stock narration and automatic finishing

With Studio running, approve an English script, then open **Voice enrollment and audition**. Choose a stock narrator and a delivery, select **Read approved script** and listen. **Use take and replace captions** copies the exact audition into the job and replaces the caption list. Save any manual timings first. Requesting another audition leaves the selected WAV alone. A script edit invalidates the selection. An uploaded or enrolled voice can still be used independently of this feature.

For a moving donor, select **Finish the Reel automatically** before rendering. The worker runs after MuseTalk, before the caption burn. It keeps the original audio and avatar checkpoints, so a change to finishing does not require generating the face again. The resulting preview requires its own approval. Leave finishing unchecked for a full 15-second control.

- **Teeth.** The tracker makes small local adjustments near the visible upper incisors. It resets around occlusions, closures and tracking discontinuities. Check the actual teeth on consecutive frames at full resolution. A smaller seam displacement does not establish anatomical consistency.
- **Sound.** The pass examines successive 150 ms windows near phrase endings and attenuates a rising low band only when energy and peak safeguards permit. The selected WAV remains unchanged. Inspect low voices and intentional pitch drops by ear.
- **Rest.** The pass uses the moving donor mouth after the final sound only when tracking and a neutral mouth allow it. The delivery keeps at least 550 ms of rest when the 15-second budget allows and honors the latest caption end. No reliable endpoint means a full-length export.
- **Eyes.** The separate blink option uses longer speech pauses and preserves gaze. Keep the donor eyes for a filmed performance. See [motion setup](../AVATAR.md).

### Install the optional local reader

Use a separate Linux CPU environment. Leave the main Studio and avatar dependencies in their own environments. Run from a permanent checkout with the same absolute STUDIO_HOME and user as the server. The setup command fetches the [stock-only model](https://huggingface.co/kyutai/pocket-tts-without-voice-cloning), checks all files against studio/pocket-model.json, and creates stock.json without overwriting an existing configuration. A moved checkout requires updating the absolute reader path. The operator owns these paths. Keep them private and writable only by that user.

~~~sh
export STUDIO_HOME="${STUDIO_HOME:-$HOME/.local/share/social-media-agent}"
pocket="$HOME/.local/share/social-media-agent/pocket-4"
python3.10 -m venv "$pocket"
"$pocket/bin/python" -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.6.0+cpu
"$pocket/bin/python" -m pip install numpy==2.1.3 scipy==1.14.1 pocket-tts==4.0.1
"$pocket/bin/python" -m pip check
"$pocket/bin/python" studio/pocket_reader.py --install
~~~

Reload the Studio page. Move stock.json out of the data directory to disable new stock takes. Existing selected WAVs remain playable. The reader loads local weights per request, uses one CPU thread and fixed decoder grouping, and has no reference-audio input. Warm and Clear change seed and sampling temperature. Contrast and Contrast with question lift use alternate spacing and punctuation for the spoken version only. The reader splits on sentence punctuation and speaks “duvet” using a phonetic spelling while retaining the written word in captions. Check abbreviations, names, pronunciation, pauses and the ending before choosing a take. A take over 15 seconds requires shortening the script.

Use these voices for private review. [Kyutai's voice sources](https://huggingface.co/kyutai/tts-voices) list Expresso (Cosette, ex04-ex02) under CC BY-NC 4.0 and VCTK (Fantine, p244) under CC BY 4.0. Check Alba MacKenna's terms separately. Review all attribution, voice, footage, model and distribution rights before sharing. The review package records the source of a selected stock take. A re-uploaded WAV has no automatically verified provenance.

### HTTP workflow

1. GET /stock-voices reports the configured names. An empty list hides the stock panel. It does not test inference.
2. POST /jobs/{id}/stock-take with the exact approved script, speaker (cosette, fantine or alba) and style (warm, clear, contrast or lift). Play the returned URL. Only one stock take runs at a time. A busy reader returns 409. A failed reader returns 502 and the previous selection remains intact.
3. POST /jobs/{id}/audition with script, audio_id, previous (the current narration filename or null) and use_timing set to true. Omitting use_timing preserves existing captions.
4. POST /jobs/{id}/render with {"finish":true,"speech_eyes":true}. Both settings are optional booleans for motion donors. For an enrolled profile without a selected WAV include profile_id. Poll GET /jobs/{id} until ready or failed. Inspect finish_report for dental_frames, treated_ends in seconds, rest_start, last_sound and frames at 30 fps. These counts describe operations, not quality scores.

Run the API checks in the Studio environment with python -m unittest studio.check_api studio.check_review_package and the pixel and audio tests in the motion environment with python -m unittest test_speech_eyes test_dental test_finishing. For a real acceptance test, duplicate an episode, audition and select a stock take, compare the downloaded narration to the audition, render a motion donor with each checkbox enabled, then inspect the final syllable, blink, last caption and review ZIP. CI uses generated fixtures and does not judge realism.

### Phrase timing and rest

Use **Contrast** to give the opening sentence a longer break and shorten the final transition. **Contrast with question lift** chooses a different random seed for questions. These are two auditions of the same sentence when it ends with a question mark. With no question mark the contrast styles share the same settings. Neither guarantees an inflection. The spoken text can include a comma in “with and without” or a dash before “then.” The approved words and captions remain unchanged.

When the local word check flags a discrepancy on a short PCM16 take, it tries the same audio with at least one more second of digital silence in memory. The first transcript and warnings remain available, with a second result under recheck if the extra pass succeeds. If only the second reading matches, listen closely to the ending. Both recognition passes can be wrong. An unavailable recheck preserves the first result. No audio file is modified.

**Relax the mouth during silent pauses** is experimental. It is off by default and requires automatic finishing. It uses the original audio channels to find quiet spans of at least 320 ms bounded by speech. The mouth is tracked again only around those spans. The effect uses current-frame pixels, easing in and releasing before the next onset. It can compress teeth into a pale line or reveal them suddenly. Check the transition at normal speed and one frame at a time. Leave this option off for the standard finish.

Pass {"finish":true,"pause_rest":true} to the render endpoint to test the pause pass on a motion donor. Changing the option invalidates the preview and rebuilds the vertical stage while reusing the avatar. Omission keeps the previous setting unless you disable finishing. The finish_report.pause_frames list uses zero-based indices at finish_report.fps, before export cadence conversion. It can be empty. Existing reports can omit the field entirely. Compare against a second render with pause_rest set to false. Preserve the first preview before rerendering.

Run python -m unittest test_phrase_rest in the motion environment for silence boundaries, stereo, speech timing, local pixel and stock delivery regressions. The Studio HTTP suite checks state changes, original take preservation and the silence recheck.

### Compare mouth finishes on the same performance

Open a ready motion job that has a saved narration and click **Copy performance for comparison**. The copy starts as a draft with the same script, visual, narration, stock credits, captions, eye settings and verified audio and avatar checkpoints. It keeps its own copy of the original preview. No profile, approval, review receipt, published status or vertical render is carried over. Copies use additional disk space. The existing **Duplicate as draft** action remains available for new performances.

Approve the unchanged script in the copy, select automatic finishing, choose a mouth finish and render. Leave the eye and pause settings unchanged for a controlled comparison. Studio puts the muted reference on the left and the new preview on the right when both underlying performance checksums match. Use the right player or the frame buttons. Different export lengths can leave the shorter video at its last frame. Browser players can drift while playing, so pause for single-frame checks. Downloads and approvals apply only to the new cut. A changed avatar or padded audio disables the paired display.

| API value | Effect |
|---|---|
| standard | Existing upper-incisor correction and rest behavior. Default. |
| steady | Adds a short-term correction of the gap between two visible front teeth. Resets on occlusion or a tracking break. |
| detail | Increases local contrast within the lip region, bounded by neighboring pixel values. |
| combined | Steady plus detail. |
| polished | Detail plus removal of narrow bright ridges on the closing seam after speech. |
| complete | Combined plus the same closing-seam treatment. |

Check the edges in motion, especially around lip contact. The steady option requires both sides of a visible central gap. It cannot re-create hidden tooth anatomy. The closing correction runs on the generated layer only while blending into a tracked, neutral donor mouth. Results depend on the input. Caption-only changes can reuse the selected vertical stage.

For API use, POST /jobs/{id}/finish-variant with the current preview sha256 and an optional title. GET /jobs/{copy}/reference?sha256={originalDigest} returns the verified reference. Approve the copy's script and POST /jobs/{copy}/render with {"finish":true,"mouth_finish":"polished"}. Omitting mouth_finish retains the previous choice when finishing is active. Turning finishing off resets the choice to standard. A change invalidates review approval and selects a separate vertical cache key. The report includes incisor_frames and detail_frames, counts at native cadence before the delivery trim.

Test the HTTP contract with python -m unittest studio.check_api studio.check_review_package. In the motion environment, use python -m unittest test_dental test_dental_detail test_finishing test_lip_detail test_phrase_rest test_speech_eyes. Check that the original still downloads unchanged, both previews seek together and the review ZIP contains the intended variant.
