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

## Sources and terms

| Component | Use and published license |
|---|---|
| [SoulX FlashHead](https://github.com/Soul-AILab/SoulX-FlashHead/tree/9bc03de06bb0de82cd6bc477804512ae06144bf2) and [FlashHead-1_3B weights](https://huggingface.co/Soul-AILab/SoulX-FlashHead-1_3B/tree/59119b6c681230c3eeee157e224ae1941746711e) | Apache-2.0 for SoulX code and model. The Lite pipeline also uses the LTX-0.9 VAE, subject to Open-RAIL-M. The publisher clarified this component license after the pinned revision. [Current model license breakdown](https://huggingface.co/Soul-AILab/SoulX-FlashHead-1_3B#license) |
| [Wav2Vec2](https://huggingface.co/facebook/wav2vec2-base-960h/tree/22aad52d435eb6dbaf354bdad9b0da84ce7d6156) | Audio features for SoulX, Apache-2.0. |
| [MuseTalk](https://github.com/TMElyralab/MuseTalk/tree/0a89dec45a0192b824e3cf4daf96c239440c5ed8) and [MuseTalk 1.5 weights](https://huggingface.co/TMElyralab/MuseTalk/tree/2bcb936e2fddb4d86db4c62fd45b387d0c061571) | MIT, audio-conditioned face inpainting. |
| [Stable Diffusion VAE](https://huggingface.co/stabilityai/sd-vae-ft-mse/tree/31f26fdeee1355a5c34592e401dd41e45d25a493) | MuseTalk VAE, MIT as listed on its model card. |
| [Whisper tiny](https://huggingface.co/openai/whisper-tiny/tree/169d4a4341b33bc18d8881c4b69c2e104e1cc0af) | MuseTalk audio features, Apache-2.0 as listed on this checkpoint. |
| [MediaPipe](https://github.com/google-ai-edge/mediapipe/tree/v0.10.9) | Apache-2.0, face landmarks for continuous footage. |

Studio uses single-GPU eager inference, PyTorch scaled dot-product attention and an import guard for SoulX's optional distributed attention package. It uses MediaPipe face boxes and a feathered lower-face composite for MuseTalk. These choices differ from the full upstream pipelines. Review upstream terms and the rights to the supplied face, motion and narration before using the result.
