# Local voice runtime

From a Linux x86-64 or WSL2 checkout with Python 3.10, its venv module and curl, run:

```bash
bash install-voice.sh
"${STUDIO_HOME:-$HOME/.local/share/social-media-agent}/venv/bin/python" -m studio.server
```

The installer creates an isolated CPU environment, downloads publisher-pinned models, and verifies the SHA-256 of every model and OpenVoice source file. Inference loads these from disk. The default data directory is `~/.local/share/social-media-agent`. To choose another directory, export an absolute `STUDIO_HOME` before both installation and startup. The app listens on `http://127.0.0.1:8767/`. The Reel renderer has its own installation instructions in the project README.

Open **Voice enrollment and speech preview**. Record or upload 3–30 seconds of clean, authorized English speech. Confirm permission, enroll the speaker, then synthesize text. Enrollment saves a speaker embedding under `$STUDIO_HOME/profiles`; generated audio is stored under `$STUDIO_HOME/audio`. The reference WAV is processed in memory. A copy of an embedding can condition future speech, so protect it with the rest of the user's private data.

On a WSL-mounted Windows drive, access to private data also follows the Windows folder's access control list. Choose a directory restricted to your account. Installers place their download cache and temporary files inside the selected data directory.

The English carrier is Kokoro-82M v1.0 with the af_heart preset (Apache 2.0). OpenVoice V2 converts its tone colour using the uploaded speaker's embedding (MIT). Pitch, accent, pacing and intonation can retain characteristics of the carrier. The reference recording and generated speech can be auditioned independently. The installed spaCy English model supplies pronunciation preprocessing. [Kokoro model card](https://huggingface.co/hexgrad/Kokoro-82M) · [OpenVoice model card](https://huggingface.co/myshell-ai/OpenVoiceV2) · [OpenVoice code](https://github.com/myshell-ai/OpenVoice)

## HTTP

| Method | Path | Request / result |
|---|---|---|
| POST | `/profiles` | Raw WAV, `Content-Type: audio/wav`, `X-Voice-Consent: yes`. Returns 201 and `profile_id`. |
| POST | `/synthesize` | JSON object with `profile_id` and 1–500 characters of English `text`. Returns 201 with `audio_id`, `url` and `duration` in seconds. |
| GET | `/audio/{audio_id}` | Returns mono 22,050 Hz PCM16 WAV. |

Use the browser panel for manual playback. To exercise all three HTTP endpoints with a locally generated eSpeak NG reference, run the following beside the running Studio. This writes one profile, one synthesized recording and a separate output WAV for listening. eSpeak NG is needed for this smoke check.

```bash
python3 voice-smoke.py --output installed-voice-check.wav
```

The same voice module also runs on native Windows x64. With uv and curl available, use `./install-voice.ps1 -DataDir 'D:\StudioData'` from PowerShell. This creates `venv-windows\Scripts\python.exe` for the voice engine and HTTP routes. The complete Reel service uses the Linux launcher. To use your own synthetic fixture in the HTTP smoke check, add `--reference /path/to/synthetic.wav`.
