# Use the private Reel Studio

Open the loopback URL printed by the Studio launcher. Each job has its own local link. Copy that URL to reopen the cut after restarting the app. The same browser also remembers the last job and enrolled profile.

1. Enter the creative brief and choose **Draft script**. Edit the spoken text, then select **Approve script** to lock it. Select **Edit script** to revise an approved cut, then approve the revision.
2. Upload a portrait or a continuous presenter MP4 with at least 15 seconds of motion. Supply visual and voice material authorized for the production. To use recorded narration, upload a PCM WAV of the approved words, up to 15 seconds.
3. To synthesize the narration, expand **Voice enrollment and speech preview**. Upload or record a clear 3–30 second reference, listen to it, confirm speaker permission and choose **Enroll voice**. The profile ID fills in automatically. You can preview separate text and download the synthesized WAV here. **Render Reel** uses the approved script. An uploaded narration takes precedence. To switch back, choose **Use enrolled voice instead**.
4. Choose **Render Reel** and leave the job open or return to its local link. When rendering finishes, play the private preview and download the MP4. After an interrupted worker, use **Retry render** to reuse completed checkpoints.
5. Review each caption’s start, end and text. **Save captions and re-export** creates a revised preview with the same rendered picture and narration. Times are in seconds from the start of the cut. Cues must run in order without overlapping. Remove all cues for a caption-free export.
6. After viewing the finished cut, choose **Approve this cut for handoff** to record approval for that specific preview file. A revised export needs its own review.

Use **Episode library** on any visit to reopen a saved cut. **Duplicate as draft** makes another episode with a copy of the visual, the brief and the current script. Give the variant a distinctive title, edit the words, then approve them and choose its narration. The source episode keeps its original video and review receipt.

For an off-workstation review, download the review package from the ready cut. Unzip it and play `preview.mp4`. The MP4 already shows the rendered captions. `captions.srt` supplies their editable timings, and `REVIEW.txt` identifies the exact video revision and its local review status at download. Download again after approving or revising a cut to update the package. Keep private media with its intended reviewers.

## Provider delivery

When a provider CLI account is connected and this exact cut has handoff approval, **Provider delivery** appears. Choose a connected account's destination, set the title and caption, and check visibility. YouTube starts private. Instagram uses public visibility.

1. Choose **Prepare provider preview**. Play that snapshot and inspect its account, title, caption, visibility and SHA-256.
2. Choose **Approve provider preview** for the reviewed snapshot. Changing the inputs requires preparing a new snapshot.
3. Use the separate upload or publish button only when you intend to submit to that account. **Check provider status** retrieves the saved receipt. A pending submission can be resumed using its existing preview ID. An unknown outcome should be checked at the provider before making further delivery decisions.

## Live browser check

With the server running, use Python with Playwright and an installed Chromium browser channel. The command creates a private job and profile. The browser routes the supplied WAV into a simulated microphone for the recording check, then tests file upload separately. Supply permitted reference speech, a matching narration and a portrait or donor. The optional render flag runs the avatar renderer, verifies the edited caption survives a browser reload and approves the test export for handoff.

```sh
python studio/check_browser.py http://127.0.0.1:PORT --channel msedge --reference REFERENCE.wav --narration NARRATION.wav --visual PORTRAIT.png --script "Words in the narration." --render
```

Run `python studio/check_delivery_ui.py --channel msedge` for the offline destination UI test. Its browser intercepts every request and simulates the provider ledger.

To verify the library and review download with two recorded scripts, use the episode-only check. It renders the original, edits a caption, duplicates the episode, approves and renders the new script, plays the result, and compares the packaged MP4 with its review receipt. Use a different recording matching each script. The optional artifacts directory keeps the variant MP4 and ZIP on this computer.

```sh
python studio/check_browser.py http://127.0.0.1:PORT --channel msedge --episode-only --render --visual PORTRAIT.png --narration FIRST.wav --script "First recording's words." --variant-narration SECOND.wav --variant-script "Second recording's words." --artifacts /absolute/private/review
```

## Audition a voice before rendering

Approve the script and open **Voice enrollment and audition**. Play the reference, enroll it with permission, then generate a speech preview. Compare takes using the selector. The local English transcript highlights possible missing, extra, repeated or changed words. Listen before deciding, especially for names and homophones.

Choose **Use this take for the Reel** to save the exact WAV as narration. It must match the approved script and fit within 15 seconds. Generating another take leaves the current narration in place. Switching the saved narration invalidates any rendered preview. Audition history lasts for the current page session. The selected narration survives a reload. Changing the script clears it.

The optional word check needs `faster-whisper==1.1.1` in Studio's Python environment and a local CTranslate2 Whisper base.en directory. Set `STUDIO_WHISPER_DIR` to that directory or put the files in `$STUDIO_HOME/models/whisper/base.en`. The server loads them offline on CPU. If transcription is unavailable, listen manually and select or download the recording.

## Plan a Reel from notes

Start Ollama locally, install the model with `ollama pull qwen2.5:7b`, and
make sure curl is on PATH. When Studio runs in WSL and Ollama runs on Windows,
set `STUDIO_WINDOWS_OLLAMA=1` before starting Studio to use Windows curl.
Only the fixed loopback chat endpoint receives notes. Attribution URLs are
stored as text. The planner never visits them. Direct **Draft script** still
works without Ollama.

1. Open **New Reel**, add a title and paste up to 4,000 characters. Include the
   action, outcome and limitations. A topic alone gives the model little evidence.
2. Choose **Plan a Reel**. Compare three openings and edit each option independently.
   For 3–5 sentences up to 36 words and 360 characters, one option retains
   the supplied sentences in order. Check the other suggestions against
   the full brief. The model picks their references and all camera directions.
   A matching quotation does not prove the generated line follows from it.
   Use **Use exact source wording** for a verbatim line. Check numbers and caveats.
3. The shot list divides 15 seconds by word count. The estimate uses 138 words
   per minute. Audition the narration for actual duration. Directions are a
   filming guide. The avatar renderer uses the supplied portrait or donor.
4. **Create editable draft** saves only the selected option. Reopen it from
   the library. The original plan stays visible after script edits, with a
   warning if the script differs. Script and release approvals are separate.

For automation, POST JSON `{"brief":"...","url":""}` to `/plans`.
Pass one of the returned `options` arrays as `beats` to POST `/jobs` with the
same brief, optional URL and title. Each beat has line, shot and evidence fields.
Planning creates no job. Edited options are temporary until draft creation.
Run `python -m unittest studio.check_api studio.check_review_package` to test
with a simulated model response. For a live check compare two takes of a
microphone test, save one as an unapproved draft, then reload its job URL.
