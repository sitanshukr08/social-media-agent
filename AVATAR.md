# Avatar inference

The production job accepts a PNG/JPEG portrait or one continuous MP4 of a single speaker and a separate PCM WAV. Supply an upper-body crop with the face clearly visible. SoulX FlashHead Lite predicts motion from a portrait. MuseTalk 1.5 uses the donor's existing movement and predicts the lower face from the narration. The exporter adds the approved audio and captions to the silent result.

## Install

Use Linux x86-64 or WSL2, Python 3.10 with venv, a CUDA-capable NVIDIA GPU and driver supporting CUDA 12.1, Git, FFmpeg with libx264, and ffprobe. On Ubuntu 22.04 install the system packages with:

```sh
sudo apt-get install python3.10-venv git ffmpeg libgl1 libglib2.0-0 libsndfile1 libgomp1
bash install-avatar.sh
```

The default installation directory is `~/.local/share/social-media-agent/avatar`. To choose a different disk, set the same absolute `STUDIO_AVATAR_HOME` when installing and starting the service. Budget about 25 GB of free space plus room for package downloads and workspace media. In WSL also check free space on the Windows volume containing the distro's virtual disk. Model downloads and the two Python environments stay outside the checkout. The running workers use local files offline. The installer verifies the SHA-256 of every required weight and model configuration. Checkpoint URLs and revision pins are in `avatar_install.py`.

## Media and checks

The portrait worker horizontally centers a square at the top of the image, then generates 512 × 512 frames at 25 fps with seed 42. The donor worker decodes source frames in chronological order, discards source audio, and processes each frame's face against the corresponding Whisper audio features. A constant 24, 25 or 30 fps shot keeps its cadence. Other time bases are sampled by timestamp at 25 fps. Resolution is capped at 1280 pixels on the long edge during donor inference. The donor must cover the entire audio master and show exactly one trackable face throughout. Extra tail footage is ignored. The worker fails if facial tracking drops out or the donor ends early. Frame-rate conversion can drop or repeat a frame at a sampling boundary. The worker never loops a segment to extend a shot.

The models synthesize moving mouth pixels. The donor's underlying filmed head and body motion is preserved. Inspect lips and teeth during fast closures in the final export. A successful decode checks the media container and frame timing; it does not establish likeness or phoneme-level accuracy.

Use the same three inputs for the GPU smoke test. Create a directory containing an authorized `portrait.png`, continuous `donor.mp4`, and `audio.wav`. This test renders both actual networks, fully decodes each result, and checks duration, frame count, and changing picture content. Supply 15 seconds of audio to exercise the production cut length.

```sh
STUDIO_AVATAR_FIXTURES=/absolute/path/to/fixture \
STUDIO_AVATAR_RESULTS=/absolute/path/to/results python3 -m unittest -v test_avatar_integration
```

## Compare lip timing on an authorized take

The production donor worker uses the current audio feature window at each donor frame. If the ordinary tracker finds no face, it retries that frame with MediaPipe's refined landmarks. Both trackers must return an unambiguous result whenever used for the final crop. A multiple-face result from the ordinary tracker stops the job immediately.

To investigate a suspected timing offset, use the installed Studio Python environment and supply one clean donor MP4 and its independent narration WAV. The following command renders two takes under the same GPU lock and produces a labeled comparison with a single soundtrack. Choose a new, private output directory.

```sh
"$STUDIO_HOME/venv/bin/python" -m studio.compare_timing motion.mp4 narration.wav /absolute/private/timing-check --delay-frames 1
```

If using the default installation, set `STUDIO_HOME="$HOME/.local/share/social-media-agent"` first. Positive delay selects earlier audio features for the current donor frame and clamps the first frame at the boundary. Body motion and soundtrack keep their original clocks. The command pads the PCM tail by less than one native picture frame when needed and records the number of added samples. The result includes silent native pictures, the shared WAV, and `review/comparison.mp4`. `review/receipt.json` records decoded panel checks, frame timestamps and per-channel audio correlations. With two already-rendered matching pictures, use `python -m studio.compare_pictures LEFT.mp4 RIGHT.mp4 MASTER.wav NEW_DIRECTORY "Left label" "Right label"` in an environment with NumPy, FFmpeg and ffprobe.

Review both sides through every contact and through the following vowel. Inspect the first tooth reveal, the seal, and the reopening together. In Studio, **Previous frame** and **Next frame** step through the delivered 30 fps cut. The native comparison retains the renderer's cadence, which can differ from the delivery cadence.

On three new authored controls, a one-frame delay reproduced 4 of 9 expected closure–reopening pairs versus 1 of 9 with production timing. All three still had parted lips during the authored pause. On a separate filmed comparison the blinded reviewer accepted 3 of 5 scorable events with production timing and 1 of 5 with delay. Both original runs failed to acquire a face on one additional donor. The refined-tracker retry recovered the 96-frame donor in a subsequent diagnostic. These small evaluations support retaining the production timing; creators can run their own matched comparison. The tests do not establish human likeness or a universal correction.

## Sources and terms

| Component | Use and published license |
|---|---|
| [SoulX FlashHead](https://github.com/Soul-AILab/SoulX-FlashHead/tree/9bc03de06bb0de82cd6bc477804512ae06144bf2) and [FlashHead-1_3B weights](https://huggingface.co/Soul-AILab/SoulX-FlashHead-1_3B/tree/59119b6c681230c3eeee157e224ae1941746711e) | Apache-2.0 for SoulX code and model. The Lite pipeline also uses the LTX-0.9 VAE, subject to Open-RAIL-M. The publisher clarified this component license after the pinned revision. [Current model license breakdown](https://huggingface.co/Soul-AILab/SoulX-FlashHead-1_3B#license) |
| [Wav2Vec2](https://huggingface.co/facebook/wav2vec2-base-960h/tree/22aad52d435eb6dbaf354bdad9b0da84ce7d6156) | Audio features for SoulX, Apache-2.0. |
| [MuseTalk](https://github.com/TMElyralab/MuseTalk/tree/0a89dec45a0192b824e3cf4daf96c239440c5ed8) and [MuseTalk 1.5 weights](https://huggingface.co/TMElyralab/MuseTalk/tree/2bcb936e2fddb4d86db4c62fd45b387d0c061571) | MIT, audio-conditioned face inpainting. |
| [Stable Diffusion VAE](https://huggingface.co/stabilityai/sd-vae-ft-mse/tree/31f26fdeee1355a5c34592e401dd41e45d25a493) | MuseTalk VAE, MIT as listed on its model card. |
| [Whisper tiny](https://huggingface.co/openai/whisper-tiny/tree/169d4a4341b33bc18d8881c4b69c2e104e1cc0af) | MuseTalk audio features, Apache-2.0 as listed on this checkpoint. |
| [MediaPipe](https://github.com/google-ai-edge/mediapipe/tree/v0.10.21) | Apache-2.0, face landmarks for continuous footage. |

Studio uses single-GPU eager inference, PyTorch scaled dot-product attention and an import guard for SoulX's optional distributed attention package. It uses MediaPipe face boxes and a feathered lower-face composite for MuseTalk. These choices differ from the full upstream pipelines. Review upstream terms and the rights to the supplied face, motion and narration before using the result.

## Continuous donor detail

New MP4 renders use the tracked lip corners to orient a soft mask on each
donor frame. The mask includes the open mouth and feathers beyond its edges.
Outside the blend, cheeks, chin and eyes come from that same frame. Use a
single visible presenter with an unobstructed mouth and natural eye motion.
The model still predicts a 256-pixel face crop. Inspect the mouth at native
size for a softer texture, especially on large faces and profile views.

Studio encodes the vertical intermediate at H.264 CRF 14 and the captioned
review at CRF 16. Expect larger files. The standalone exporter keeps its
existing default. A caption revision reuses the prior performance checkpoint.
Duplicate a job to compare a fresh render without changing the original.

Run `python -m unittest test_avatar_timing test_studio` with NumPy and FFmpeg.
For visual review compare the same donor, audio and captions across revisions.
Check several mouth contacts, compare freckles against the source, and step
through blinks. A change to overall output dimensions cannot restore skin
texture lost within the model crop.

## Blinks during speech pauses

For a steady MP4 with a front-facing presenter and open eyes, select **Blink
during longer pauses** before rendering. The option starts off. Studio uses a
mono copy of the narration to find internal pauses of at least 280 ms and
spaces blink centers at least 4.5 seconds apart. It leaves gaze alone. A
steady read or silence after the last word adds no blink. Inspect the
eyelids and lash edges at full size. Keep the option off for filmed performances.
Previous takes retain their timing on caption edits. Use a new variant
with the clean donor to compare a new performance against an earlier one.

Studio checks the full normalized donor first. If the face is too small,
oblique, unstable or already blinking, or there are no usable audio cues,
Studio keeps the existing eyes. The ready episode shows the outcome. The
usual single-face requirement for mouth generation still applies. A second
tracking pass adds CPU time. The setting is specific to the selected donor.

POST `{"speech_eyes":true}` to `/jobs/{id}/render` with the usual profile ID
if required. Use a JSON boolean. Omission retains the job's current setting.
Switching the setting invalidates the old rendered approval and picture cache.
On success, read `eye_timeline.applied` before interpreting `blinks` (seconds)
and `gaze` (seconds and signed strength). Caption-only revisions can reuse the
performance. Run `python -m unittest test_speech_eyes` in the avatar environment
to include the pixel-locality test.
