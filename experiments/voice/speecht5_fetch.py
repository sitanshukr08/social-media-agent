"""Fetch or verify the pinned models for the optional SpeechT5 CPU benchmark."""
import argparse
import json
import os
from pathlib import Path

from fetch import asset

MODELS = {
    "microsoft/speecht5_tts": {
        "revision": "30fcde30f19b87502b8435427b5f5068e401d5f6",
        "sha256": {
            "added_tokens.json": "74be21ecff0a1fb1f304fe7c72ab21e4f0c046f8359fdf2852eb1b80967069ad",
            "config.json": "2caf62dde93699a90cfc35ff2a8de27b02b479a0c98881cbc55f9682cc43e258",
            "preprocessor_config.json": "9461d890ff65badba5ad726f9059436bc69963883dc803fa6ed3cdb8f8af3687",
            "pytorch_model.bin": "d60d28067349ef66b50d8cd643ae56b6d6b8f27def929bc4ef6fcad907954190",
            "special_tokens_map.json": "2a098b61fe8ec4cfd7674832ca00b4268c07569743a4ad15c8164e8f60ebf981",
            "spm_char.model": "7fcc48f3e225f627b1641db410ceb0c8649bd2b0c982e150b03f8be3728ab560",
            "tokenizer_config.json": "d589430c619db2d95ff0fa757a187b55ef5ea44eff7fb08a6fbf0e78e32a6247"
        }
    },
    "microsoft/speecht5_hifigan": {
        "revision": "bb6f429406e86a9992357a972c0698b22043307d",
        "sha256": {
            "config.json": "ac281bbb65c617a3fe7c5c082c8106f5a35b14d236b6a12f99cbbb12e576ab96",
            "pytorch_model.bin": "b171e9bcd8a2b50dc9780040478dfa26783a9ee4be012cf5776914f091d6887b"
        }
    },
    "speechbrain/spkrec-xvect-voxceleb": {
        "revision": "56895a2df401be4150a159f3a1c653f00051d477",
        "sha256": {
            "classifier.ckpt": "e84a7cf53ea54fb43298d650f4e2d2bfd9d49b28e7a6ef70aa7d21b05f7d1700",
            "embedding_model.ckpt": "9d96cafa0ede1a84799b67dc9b5645f31f5b7d094e7e4775e5d5c12547883a93",
            "hyperparams.yaml": "695372d672cb5506d4f267f8e10c54a8915ac14a2f37e23497bfee44100762c4",
            "label_encoder.txt": "25876a0d95aa0e44f4f53ae20b2bd4ccad1ccefc67c69b8824bfafe1f4d66894",
            "mean_var_norm_emb.ckpt": "d061fe599653c74757602c3cdba996fecc64c6188a422152714b922ebc5df640"
        }
    }
}


def prepare(data, verify):
    folder = data / "speecht5" / "models"
    for repo, manifest in MODELS.items():
        model_name = repo.split("/")[1]
        revision = manifest["revision"]
        for name, expected in manifest["sha256"].items():
            url = f"https://huggingface.co/{repo}/resolve/{revision}/{name}?download=true"
            asset(folder / model_name / name, url, expected, verify)
        print(f"Verified {repo} at {revision}", flush=True)
    if not verify:
        (folder / "receipt.json").write_text(json.dumps(MODELS, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="Private benchmark data root")
    parser.add_argument("--verify", action="store_true", help="Read-only, offline hash check")
    args = parser.parse_args()
    os.umask(0o077)
    prepare(args.data, args.verify)
