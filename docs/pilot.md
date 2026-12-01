# Private creator pilot

This trial uses the creator's own recordings on the local machine. It requires Python 3.9+, FFmpeg and ffprobe on PATH. Voice generation additionally requires the Voice Studio loopback service with its model installed. The operator supplies avatar renders from the available renderer. All commands run from the repository root.

## Capture

Choose a private folder outside every Git checkout, accessible only to the creator and operator. Run `python pilot/pilot.py init PRIVATE_DIR`. A reviewer can keep the sealed materials in a separate account until lock if independent custody matters. The local lock is a workflow check, not encryption.

| Private location | Record or write |
|---|---|
| enrollment/conversational.wav, animated.wav, pauses.wav (all under enrollment/) | Three distinct 20–25 s solo takes with the same microphone and room. Use everyday channel delivery, expressive delivery and natural pauses respectively. Use different words from either evaluation line. |
| donor/portrait.png, donor/motion.mp4 | A clear chest-up PNG and continuous 20-second vertical MP4 of the same creator. Blink, smile and turn slightly. Keep the mouth visible. |
| evaluation/filmed.mp4, evaluation/line.txt | One 10–15 s real performance and its exact UTF-8 transcript. Include “maybe we can” and record at a known frame rate. |
| sealed/filmed.mp4, sealed/line.txt | A different 10–15 s channel-style passage with a name or emphasis worth testing. Keep the performance and words unseen by the model operator during development. |
| operator/brief.txt | Intended audience, topic, delivery and private example Reel if useful. |

Set local_use_approved to true in pilot.json only after the creator approves the described local processing. Use kind “fixture” for an artificial test. The service may retain embeddings and generated media on its own disk. Both locations need private access controls.

## Run the development trial

Replace PRIVATE_DIR with the local path. Outputs are write-once. For retests use a new private trial folder or archive the output directory and its matching operator key together.

1. Run `python pilot/pilot.py prepare PRIVATE_DIR`. Give inference tools only prepare-dev/. It contains the enrollment WAVs, portrait, a silent motion clip, transcript and real.wav extracted from the filmed performance. The operator must verify that the recordings are genuinely independent, including re-encodes. File comparisons only catch exact reuse.
2. Run `python pilot/pilot.py generate PRIVATE_DIR` with Voice Studio running on loopback (default port 8767, override with --port). This enrolls three profiles and synthesizes identical text with each, saving renders/dev/{conversational,animated,pauses}.wav. For an existing service run, those same outputs can be supplied manually. If a current baseline speaks the same text, add renders/dev/baseline.wav.
3. Run `python pilot/pilot.py listen PRIVATE_DIR`. Give the listener only listen-dev/. Open index.html locally. Rate each anonymous sample before revealing operator/listen-dev-key.json. Five means the creator would publish it as heard, three means a noticeable defect, and one means unusable. Enter timestamps and errors for words, names, pauses and emphasis. The operator may record independent verifier scores beside these judgments.
4. Render chronological MuseTalk and the v2/hybrid method with the same staged motion, framing and real.wav. Save renders/dev/chronological.mp4 and hybrid.mp4. Run `python pilot/pilot.py methods PRIVATE_DIR`. The three panels are filmed original, chronological and hybrid. Review their common recorded soundtrack and step one frame at a time around m/b/p. Record tooth fades, mouth-edge instability, repeats and their timestamps in ratings.csv. Mark a missing renderer as untested.
5. Using the preferred renderer, save a recorded-audio take as renders/dev/real-avatar.mp4 and a selected clone-audio take as clone-avatar.mp4 with the clone's soundtrack. Start each at the same script origin. For timeline comparison, use the filmed duration, preserving the cloned delivery speed and recording any padding or truncation explicitly. Run `python pilot/pilot.py compare PRIVATE_DIR`. The three panels are the film, recorded-audio avatar and clone-audio avatar. recorded-audio.mp4 and clone-audio.mp4 switch soundtracks on the identical visual timeline. The compositor samples at 24 fps and aligns clip starts. Pronunciation or pacing differences remain visible.

## Freeze and review the unseen line

Save operator/settings.json with selected_variant (conversational, animated or pauses), renderer, model/checkpoint versions, crop, offsets and settings needed to repeat inference. Run `python pilot/pilot.py lock PRIVATE_DIR`. The lock fingerprints the three enrollments, donor, sealed media, transcript and settings. Run prepare, generate, listen and compare with `--stage sealed`; supply corresponding render files under renders/sealed/. Use the previously selected variant and frozen renderer for the primary result. Post-reveal adjustments belong in a new development trial.

Keep ratings and timestamped defects local. Record the creator's explicit publish decision after listening and phone playback. Check a full decode of the final 1080 × 1920 Reel, words and names, alignment, likeness, visible consonant closures and motion continuity. A harness run, a model render, an unseen-line result and creator approval are four distinct outcomes.
