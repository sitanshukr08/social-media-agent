"""Fetch exact upstream source and the small subset of weights the workers use."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from huggingface_hub import hf_hub_download

ROOT = Path(os.environ["STUDIO_AVATAR_HOME"])
SOURCES = {"soulx": ("Soul-AILab/SoulX-FlashHead", "9bc03de06bb0de82cd6bc477804512ae06144bf2"),
           "musetalk": ("TMElyralab/MuseTalk", "0a89dec45a0192b824e3cf4daf96c239440c5ed8")}
MODELS = [
    ("soulx","SoulX-FlashHead-1_3B","Soul-AILab/SoulX-FlashHead-1_3B","59119b6c681230c3eeee157e224ae1941746711e",
     ["Model_Lite/config.json","Model_Lite/diffusion_pytorch_model.safetensors","VAE_LTX/config.json","VAE_LTX/diffusion_pytorch_model.safetensors"]),
    ("soulx","wav2vec2-base-960h","facebook/wav2vec2-base-960h","22aad52d435eb6dbaf354bdad9b0da84ce7d6156",
     ["config.json","model.safetensors","preprocessor_config.json"]),
    ("musetalk","","TMElyralab/MuseTalk","2bcb936e2fddb4d86db4c62fd45b387d0c061571",
     ["musetalkV15/musetalk.json","musetalkV15/unet.pth"]),
    ("musetalk","sd-vae","stabilityai/sd-vae-ft-mse","31f26fdeee1355a5c34592e401dd41e45d25a493",
     ["config.json","diffusion_pytorch_model.bin"]),
    ("musetalk","whisper","openai/whisper-tiny","169d4a4341b33bc18d8881c4b69c2e104e1cc0af",
     ["config.json","preprocessor_config.json","pytorch_model.bin"]),
]


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda:file.read(4*1024**2),b""):
            sha.update(block)
    return sha.hexdigest()


def prepare():
    hashes = json.loads(Path(__file__).with_name("avatar-model-sha256.json").read_text())
    for backend,(repo,revision) in SOURCES.items():
        dest = ROOT/backend/"code"
        marker = dest/".studio-revision"
        if not marker.exists():
            if dest.exists():
                raise ValueError(f"Unrecognized code directory for {backend}. Supply a fresh install directory.")
            with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
                checkout = Path(temp)/"upstream"
                subprocess.run(["git","init","-q",str(checkout)],check=True)
                subprocess.run(["git","-C",str(checkout),"fetch","-q","--depth","1",
                                f"https://github.com/{repo}.git",revision],check=True)
                subprocess.run(["git","-C",str(checkout),"checkout","-q","--detach","FETCH_HEAD"],check=True)
                (checkout/".studio-revision").write_text(revision)
                checkout.rename(dest)
        if marker.read_text().strip()!=revision:
            raise ValueError(f"Wrong upstream revision for {backend}.")
    # Upstream imports its optional distributed runtime even for one GPU. Guard only those
    # imports; keep all prediction code and PyTorch's existing SDPA fallback intact.
    source=ROOT/"soulx/code/flash_head/src/modules/flash_head_model.py"
    text=source.read_text()
    start="from xfuser.core.distributed import ("
    end="from xfuser.core.long_ctx_attention import xFuserLongContextAttention"
    if "if dist.is_initialized():\n    "+start not in text:
        left=text.index(start)
        right=text.index(end,left)+len(end)
        text=text[:left]+"if dist.is_initialized():\n"+"\n".join("    "+s for s in text[left:right].splitlines())+text[right:]
        source.write_text(text)
    for backend,folder,repo,revision,files in MODELS:
        dest=ROOT/backend/"models"/folder
        for name in files:
            path=dest/name
            key=path.relative_to(ROOT).as_posix()
            if not path.is_file() or digest(path)!=hashes[key]:
                hf_hub_download(repo,name,revision=revision,local_dir=dest,force_download=True)
                if digest(path)!=hashes[key]:
                    raise ValueError(f"Model checksum mismatch for {key}.")

    for name in SOURCES:
        root = ROOT/name
        check = ("import torch,transformers,diffusers,mediapipe,json; "
                 "assert torch.cuda.is_available(), 'CUDA is unavailable'; "
                 "print(json.dumps(dict(torch=torch.__version__,transformers=transformers.__version__,"
                 "diffusers=diffusers.__version__,device=torch.cuda.get_device_name())))")
        versions = subprocess.check_output([str(root/"venv/bin/python"),"-c",check],text=True)
        (root/"installed.json").write_text(json.dumps(json.loads(versions),indent=2)+"\n")


if __name__=="__main__":
    prepare()
