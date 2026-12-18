# Run the private production studio

The studio turns a supplied brief into a script you can edit, then makes a vertical cut up to 15 seconds long. You can record the approved words yourself or synthesize them from an authorized reference. A portrait drives SoulX-FlashHead-Lite. An independent, continuous donor shot drives MuseTalk. Both routes produce actual audio-conditioned video.

See [stock narration and automatic finishing](docs/finishing.md) for optional local voices, sentence timing, dental corrections, ending treatment and trimmed motion exports.

## Install and start

Use x86-64 Linux or WSL2, Python 3.10, an NVIDIA CUDA-capable GPU for animation, and FFmpeg/ffprobe with H.264, AAC and the subtitles filter. Allow disk space for the environments, cached downloads, model weights and private render checkpoints. On Ubuntu 22.04 install the OS prerequisites:

```sh
sudo apt-get update
sudo apt-get install python3.10-venv git curl ca-certificates ffmpeg espeak-ng libsndfile1 libgl1 libglib2.0-0 libgomp1 fonts-dejavu-core build-essential
```

Choose the data location **before** installing. By default the models, runtime and job data live in `~/.local/share/social-media-agent`. To use a larger disk, export `STUDIO_HOME` as an absolute directory on it. On WSL, check free space on the Windows volume hosting the distro as well as inside Linux. A virtual disk can report more free space than the host can supply. The Linux filesystem generally installs Python packages faster than a Windows mount.

```sh
bash install-voice.sh
bash install-avatar.sh
bash start-studio.sh
```

Open [the studio](http://127.0.0.1:8767/). Set `STUDIO_PORT` to another unused port if necessary. To keep GPU dependencies on a separate disk, set the same absolute `STUDIO_AVATAR_HOME` during avatar installation and startup. Model downloads happen during setup. The studio reads the installed models locally at inference time. The installers pin the primary package versions, source revisions and model weights. System packages and transitive Python dependencies follow the compatible platform resolver.

`GET /health` reports whether voice inference initializes and which avatar installations contain their required files. Actual GPU compatibility is verified by rendering. [Voice setup and permissions](VOICE.md) · [Avatar setup and model terms](AVATAR.md) · [Browser workflow](studio/USAGE.md)

## Verify a private deployment

Use a separate port and an empty job library when qualifying a new installation.
The application checkout, Python environments, model files and job library
have separate lifetimes. A clean clone using existing weights tests code
portability. To test an empty machine, install the prerequisites and run both
installers above in a new data directory first. For stock narration, follow
the [reader setup](docs/finishing.md) and verify the absolute reader path in
`stock.json` points into the checkout being tested.

With the server running, use a rights-cleared 15-second donor and matching WAV
outside the checkout. Choose a new output directory and supply the spoken text.

```sh
curl --fail http://127.0.0.1:8767/health
python3.10 -m studio.smoke "$DONOR" --narration "$WAV" --script "$SCRIPT" --out "$RESULTS"
```

The smoke test creates a private episode and verifies that changing the
captions preserves generation checkpoints. Repeat with a portrait to exercise
the other backend. Reopen the job after restarting the server. Confirm playback,
download the review ZIP and compare its preview to the selected MP4. When
testing finishing, compare a motion variant against its reference with the
same soundtrack. A ready health response alone cannot verify GPU rendering.

Keep the previous checkout for rollback and back up the private data directory
with workers idle before upgrading. Restore the previous reader path if rolling
back. Keep Studio on loopback. It assumes a single trusted local operator.
Live account connection and publishing require separate provider checks.

## Review a cut

1. Open an existing episode from the library, duplicate one to make a variant, or enter a title and factual brief for a new episode. The offline draft uses opening sentences that fit a 32-word target. Edit those words into the intended narration, then approve the script.
2. Add a PNG/JPEG portrait or an MP4 with at least 15 continuous seconds showing one clear face. Select a portrait or donor independent of any performance held out for evaluation. The moving donor supplies the filmed head and body performance. The model resynthesizes the mouth.
3. Upload a WAV of the approved words, choose a stock take, or select a locally enrolled voice profile. Uploaded narration takes priority. The default export preserves its timing from time zero and adds silence to 15 seconds. A longer reading requires a shorter cut.
4. Render, listen and inspect the preview. Captions initially divide the script into short groups timed in proportion to word count over the supplied WAV. These are editable draft timings. Change wording or times and export again. The app reuses the saved speech, animated picture and vertical base.
5. Approve the reviewed cut for handoff. The receipt binds to the SHA-256 of its MP4. Editing the script, media or captions clears approval. This action stays on this machine. Provider-specific preview, approval and submission are separate actions when the companion publishing package is installed and an account is connected.

Each bookmarked job survives a browser refresh or server restart. A worker holds a per-job file lock, and a detached render can finish while the HTTP process restarts. After worker failure, retry the same job. Completed stages carry input keys and artifact hashes. A changed or corrupt checkpoint is rendered again. Use a new job when intentionally changing model builds. The directory under `STUDIO_HOME/jobs/JOB_ID` contains private source uploads, checkpoints, logs and the final `preview.mp4`. Place the whole studio home outside version control. Restrict access through your OS account.

## Local HTTP contract

All routes are loopback-only. Send JSON for control actions and raw bytes for uploads. The job state includes `id`, `approved`, `status`, `error`, captions and completed checkpoints. Render returns HTTP 202. Poll the job until `ready` or `failed`.

| Method and route | Input or result |
|---|---|
| GET /jobs | Saved episodes, most recently updated first. Includes title, brief, status, script approval and current cut review status. |
| POST /jobs | Object with brief and optional title (up to 80 characters). Returns editable script and job ID. |
| POST /jobs/ID/duplicate | Optional JSON object with title. Creates a distinct draft with the brief, current script and a private copy of the visual. Choose narration and approve the new draft. Captions, render checkpoints, cut approval and distribution state start fresh. |
| PUT /jobs/ID/script | Object with script. Changing the text clears its recorded narration and approval. |
| POST /jobs/ID/approve | Approve the displayed script. |
| PUT /jobs/ID/visual | Raw image/png, image/jpeg or video/mp4. |
| PUT /jobs/ID/narration | Raw audio/wav. |
| DELETE /jobs/ID/narration | Switch from an uploaded recording to enrolled voice synthesis. |
| POST /jobs/ID/render | Empty JSON object for recorded narration or retry. Supply profile_id for synthesized speech. |
| GET /jobs/ID | Read persisted state. |
| PUT /jobs/ID/captions | Object with captions, each containing start, end in seconds, and text. Submit render again. |
| GET /jobs/ID/preview | Play or download the current MP4. An optional sha256 query pins the revision. |
| GET /jobs/ID/review-package?sha256=DIGEST | Download the current ready revision and its review materials as a ZIP. Copy the lowercase digest from preview_sha256. |
| POST /jobs/ID/approve-preview | Object with the displayed sha256. Saves a local review receipt. |
| GET /destinations | Optional publishing package availability and connected destinations. |

The existing `POST /profiles`, `POST /synthesize`, and `GET /audio/ID` contracts remain available. For the legacy `POST /reels` shortcut, set `STUDIO_DEFAULT_PORTRAIT` to an authorized local PNG or JPEG and send the generated `audio_id`. Poll the returned `status_url` and retrieve the video at its `url`. The standalone `reel.py` exporter still runs independently.

## Verify an installation

```sh
python3 -m unittest -v
python3 -m studio.smoke PORTRAIT.png --narration RECORDED.wav --script "Exact recorded words." --out /absolute/private/check-1
```

Use a new output directory for each smoke run. Substitute a 15-second donor MP4 for the portrait to exercise the moving-video path. To exercise the complete cloned-speech route, replace `--narration` with `--profile PROFILE_ID`. The smoke test downloads two real movies, changes a caption timing, checks both digests and confirms the second export reused all generation checkpoints. The normal CI suite uses generated media fixtures without GPU downloads. Human judgments of speaker likeness, lip closures and naturalness require separate evaluation.

## Optional distribution integration

With the companion publishing package installed, connect accounts locally as described in its documentation. The Studio uses the same publishing state directory as the CLI. To override it, set an absolute `STUDIO_PUBLISHING_HOME` and pass the same directory to the publishing CLI. After you approve a local cut, preview the destination-specific snapshot, review its account, visibility, text and media, approve that revision, then submit explicitly. The UI can resume a pending upload using its saved ID. If the provider cannot confirm a result, inspect the remote account before making another attempt.

### Download a review package

A ready preview can be shared for private review before or after handoff approval. The ZIP contains the exact `preview.mp4`, UTF-8 `captions.srt`, and `REVIEW.txt`. Empty captions produce an empty subtitle file. The note identifies how the picture and narration were made, lists the MP4's SHA-256, and records whether that exact cut had handoff approval when the package was requested. Confirm personal credits and source licensing separately with the creator.

The endpoint checks the snapshot bytes against the requested digest. A stale cut, missing snapshot, failed integrity check or busy render returns HTTP 409. Refresh the job before retrying. The archive is generated for the request and discarded after the download ends.
