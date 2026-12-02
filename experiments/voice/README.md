# Reproduce the four-speaker CPU voice benchmark

The [measured results](RESULTS.md) include both frozen unseen sets, speaker-specific margins, pitch and timing. The optional [SpeechT5 comparison](SPEECHT5.md) uses a different architecture and isolated dependencies.

Run these commands from the checkout root on x86-64 Linux or WSL2. The benchmark uses the same `studio.voice.Engine.embed` and `Engine.speak` calls as the Studio HTTP service. It needs CPU, Python 3.10, curl, FFmpeg, libsndfile and espeak-ng. Set the two private directories outside the checkout. Each experiment needs a fresh data directory so older renders and freeze decisions cannot enter the comparison. The model runtime can be reused. [Studio installation](../../STUDIO.md)

```bash
set -euo pipefail
umask 077
export STUDIO_HOME="$HOME/.local/share/social-media-agent"
data="$HOME/.local/share/arctic-voice-run-01"
mkdir -p "$data"
bash install-voice.sh
py="$STUDIO_HOME/venv/bin/python"
exp=experiments/voice
eval_dir="$data/evaluator-packages"
"$py" -m pip install --no-deps --target "$eval_dir" \
  Resemblyzer==0.1.4 webrtcvad-wheels==2.0.14 \
  faster-whisper==1.1.1 ctranslate2==4.6.0 av==14.2.0
export PYTHONPATH="$eval_dir"
checkpoint="$eval_dir/resemblyzer/pretrained.pt"
asr="$data/asr"
"$py" "$exp/fetch.py" "$data"
"$py" "$exp/fetch.py" "$data" --verify
```

The installer verifies Kokoro and OpenVoice weights and installs the pinned runtime. The scoring packages live in an isolated import directory alongside that runtime. The observed run used Python 3.10.12, Torch 2.5.1+cpu, Kokoro 0.9.4, NumPy 1.26.4, SciPy 1.13.1, soundfile 0.12.1, librosa 0.11.0 and tokenizers 0.21.4. The verifier uses WebRTC VAD. Whisper uses CPU INT8, beam width 5 and temperature 0. AV decodes the input audio. [Runtime requirements](../../voice-requirements.txt) · [Verified Studio model manifest](../../voice_install.py)

## Run the frozen comparison

```bash
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 CUDA_VISIBLE_DEVICES=""
"$py" "$exp/run.py" "$data" dev
"$py" "$exp/score.py" "$data" dev "$checkpoint" "$asr"
"$py" "$exp/audit.py" "$data" dev
"$py" "$exp/report.py" "$data" dev
"$py" "$exp/freeze.py" "$data"
cat "$data/freeze.json"
```

Keep the freeze receipt with its development-score digest before running the two unseen sets. Generation reads the baseline and challenger names from this file. The two sets use independent utterance IDs from the same four speakers. All conditions use the same sentence for a given ID. Success on these tests measures generalization to other sentences within this small gallery. [Preregistered split and choice rule](PROTOCOL.md)

```bash
for split in test replicate; do
  "$py" "$exp/run.py" "$data" "$split"
  "$py" "$exp/score.py" "$data" "$split" "$checkpoint" "$asr"
  "$py" "$exp/audit.py" "$data" "$split"
  "$py" "$exp/report.py" "$data" "$split"
done
"$py" "$exp/paired.py" "$data"
"$py" "$exp/gallery.py" "$data" "$checkpoint"
"$py" "$exp/stress.py" "$data" generate
"$py" "$exp/stress.py" "$data" evaluate --checkpoint "$checkpoint" --asr "$asr"
```

Each split contains generated WAVs, generation-only timing, scores per utterance, and summary counts. Compute WER from total word errors divided by total reference words. A target margin is the target cosine similarity minus the largest of three impostor similarities. Inspect the real and stock controls once per distinct recording when counting independent observations. Wall-clock timings depend on hardware, thread scheduling and concurrent jobs. The stochastic conversion, floating-point implementation and randomized blind presentation can produce differences between runs.

The optional gallery diagnostic recomputes the original development scores, then rescores the same recordings with four-utterance centroids and four leave-one-utterance-out centroids. It writes `dev/gallery-sensitivity.json`. The stress check uses development prompts to measure sensitivity to enrollment and generation seed. Both preserve the original selection receipt.

Across all six development galleries, genuine recordings retrieved the correct speaker on 12/12 prompts. Baseline and pooled enrollment each retrieved 10/12. Both assigned SLT's a0072 and a0073 to CLB in every gallery. The median SLT target margin ranged from −0.0470 to −0.0254 for baseline, −0.0559 to −0.0267 for pooled enrollment, and +0.0803 to +0.1374 for genuine recordings. A fresh verifier installation reproduced the original four-way cosine scores within 1.2 × 10⁻⁷. Gallery construction therefore leaves the two observed errors intact for this encoder and these development utterances.

Open each held-out split's `blind/index.html` locally. Complete `ratings.csv` before consulting the operator's key outside that directory. Genuine listening ratings require a listener. Speaker retrieval, pitch range and ASR scores are machine measurements.

## Source integrity and terms

The development-only enrollment check and embedding-strength experiment use identical carrier spectra within each pair. Run them with the original data root and evaluator paths. The second command writes the supplemental decision receipt. [Embedding-strength protocol](EXTRAPOLATION.md)

```bash
"$py" "$exp/extrapolate.py" "$data" dev "$checkpoint" "$asr"
"$py" "$exp/extrapolation_report.py" "$data" dev
"$py" "$exp/matched_enrollment.py" "$data" "$checkpoint" "$asr"
```

### Assets

- CMU ARCTIC supplies the four recorded research speakers BDL, CLB, RMS and SLT. Keep the Carnegie Mellon copyright notice, author credits, terms and disclaimer accompanying the audio. Mark synthesized or altered performances as derivatives. This benchmark uses the corpus sentences for private speech-synthesis research. The footage and personal profiles from other Studio workflows have no role here. [CMU ARCTIC project](http://festvox.org/cmu_arctic/) · [Pinned recording mirror](https://huggingface.co/datasets/MikhailT/cmu-arctic/tree/b88ad416e092c4dfdffc6071f4b8e2d057a160f9) · [Corpus license copy](https://huggingface.co/datasets/kth-tmh/cmu_arctic/blob/8c47484d8875cfac5a6b605e6cc364320ab123ba/LICENSE)
- The fetcher checks all 92 mono, 16 kHz recordings and their transcripts against two frozen SHA-256 digests. It verifies the dataset revision in the file URLs returned by the rows service. A publisher revision change or differently encoded WAV causes a clear failure. The offline `--verify` mode checks existing files. Supply `--asr /absolute/path/to/base.en` to reuse a matching four-file evaluator installation. [Fetch URLs and SHA-256 constants](fetch.py)
- The stock Kokoro choices are af_heart, af_bella, af_nicole, am_adam and am_michael. Every voice file uses the same model revision. The Studio installer supplies af_heart under `$STUDIO_HOME/models/voice/kokoro` and the fetcher puts the four alternatives directly under `$data`. The converter path is `$STUDIO_HOME/models/voice/converter`. Kokoro lists Apache-2.0 and OpenVoice V2 uses MIT. [Kokoro model card](https://huggingface.co/hexgrad/Kokoro-82M/blob/f3ff3571791e39611d31c381e3a41a3af07b4987/README.md) · [OpenVoice license](https://github.com/myshell-ai/OpenVoice/blob/74a1d147b17a8c3092dd5430504bd83ef6c7eb23/LICENSE)
- The independent verifier is the Apache-2.0 Resemblyzer 0.1.4 wheel checkpoint, SHA-256 `39373b86598fa3da9fcddee6142382efe09777e8d37dc9c0561f41f0070f134e`. The MIT-licensed Whisper base.en conversion is pinned and hash-checked by the fetcher. The per-utterance transcript, rank, margins and genuine recording controls remain available for auditing each metric. [Resemblyzer package](https://pypi.org/project/Resemblyzer/0.1.4/) · [Whisper model card](https://huggingface.co/Systran/faster-whisper-base.en/blob/3d3d5dee26484f91867d81cb899cfcf72b96be6c/README.md)
