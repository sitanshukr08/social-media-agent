# Independent synthesis architecture check

Compare Microsoft's SpeechT5 TTS with its HiFi-GAN vocoder against the deployed Studio baseline on the development prompts a0072–74 for BDL, CLB, RMS and SLT. Use each speaker's enrollment A (a0060–63) to extract a normalized SpeechBrain x-vector. Use the existing Resemblyzer gallery only for evaluation. Fix seed 12 plus utterance number across speakers. Run CPU inference with two Torch threads and the model's default generation settings. Score raw output without duration or pitch correction.

This is a secondary, development-only comparison. The original freeze and unseen comparison keep their own decision rule. A separate confirmation would require higher SLT retrieval, stable CLB and total retrieval, and no increase in development word errors relative to the Studio baseline. An alternative that fails these checks stays outside Studio.

## Optional local reproduction

Complete the main benchmark's development stage first. Use the same absolute private data root, Studio runtime, evaluator directory and checkout-root shell variables (`data`, `py`, `exp`, `eval_dir`, `checkpoint`, `asr`). The optional model set occupies 669,269,814 bytes. The architecture uses its own package directory and CPU TorchAudio matched to Studio's Torch 2.5.1+cpu. [Main setup](README.md)

```bash
sb_dir="$data/speecht5-packages"
"$py" -m pip install --no-deps --target "$sb_dir" \
  --index-url https://download.pytorch.org/whl/cpu torchaudio==2.5.1+cpu
"$py" -m pip install --no-deps --target "$sb_dir" \
  speechbrain==1.0.3 HyperPyYAML==1.2.2 sentencepiece==0.2.0 \
  ruamel.yaml==0.18.10 ruamel.yaml.clib==0.2.12
"$py" "$exp/speecht5_fetch.py" "$data"
"$py" "$exp/speecht5_fetch.py" "$data" --verify
export PYTHONPATH="$sb_dir:$eval_dir"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 CUDA_VISIBLE_DEVICES=""
"$py" "$exp/speecht5.py" "$data" "$checkpoint" "$asr"
```

The fetcher checks the SHA-256 of all 14 model and configuration files on each run, downloads only missing or mismatched files and keeps a private receipt under `speecht5/models`. Its `--verify` mode checks an existing installation offline. The model sources are the Microsoft SpeechT5 text-to-speech and HiFi-GAN releases and the SpeechBrain x-vector encoder. [SpeechT5](https://huggingface.co/microsoft/speecht5_tts/tree/30fcde30f19b87502b8435427b5f5068e401d5f6) · [HiFi-GAN](https://huggingface.co/microsoft/speecht5_hifigan/tree/bb6f429406e86a9992357a972c0698b22043307d) · [SpeechBrain x-vector](https://huggingface.co/speechbrain/spkrec-xvect-voxceleb/tree/56895a2df401be4150a159f3a1c653f00051d477)

Each generated waveform, timing and independent score row goes under `$data/speecht5/dev`. To compare, select the 12 `kind=clone` rows from its `scores.json` and match each by speaker and utterance ID with the 12 `variant=baseline, kind=clone` rows in `$data/dev/scores.json`. Both files include ASR error and reference-word counts, target margins and generation times. The sample rate is 16 kHz for SpeechT5. Its architecture directly predicts speech from text and the x-vector, so the only audio controls here are genuine corpus readings.
