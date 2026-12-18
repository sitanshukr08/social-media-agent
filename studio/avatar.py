"""Offline GPU workers for a portrait or a continuous single-speaker donor."""
import fcntl
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

BACKENDS = {
    "soulx": ["code/flash_head/inference.py",
              "models/SoulX-FlashHead-1_3B/Model_Lite/diffusion_pytorch_model.safetensors",
              "models/SoulX-FlashHead-1_3B/Model_Lite/config.json",
              "models/SoulX-FlashHead-1_3B/VAE_LTX/diffusion_pytorch_model.safetensors",
              "models/SoulX-FlashHead-1_3B/VAE_LTX/config.json",
              "models/wav2vec2-base-960h/model.safetensors",
              "models/wav2vec2-base-960h/config.json",
              "models/wav2vec2-base-960h/preprocessor_config.json"],
    "musetalk": ["code/musetalk/models/unet.py", "models/musetalkV15/unet.pth",
                 "models/musetalkV15/musetalk.json", "models/sd-vae/config.json",
                 "models/sd-vae/diffusion_pytorch_model.bin", "models/whisper/pytorch_model.bin",
                 "models/whisper/config.json", "models/whisper/preprocessor_config.json"],
}


def model_home():
    home = Path(os.environ.get("STUDIO_HOME", Path.home()/".local/share/social-media-agent"))
    folder = Path(os.environ.get("STUDIO_AVATAR_HOME", home/"avatar"))
    if not folder.is_absolute():
        raise ValueError("Use an absolute avatar data directory.")
    return folder


def readiness():
    root = model_home()
    return {name: all((root/name/file).is_file() for file in ["venv/bin/python", "installed.json", *files])
            for name, files in BACKENDS.items()}


def render(visual: Path, audio: Path, output: Path, *, conditioning_delay_frames=0, speech_eyes=False):
    """Build a silent H.264 picture. The export step owns the final audio track."""
    visual, audio, output = (
        Path(visual).resolve(strict=True), Path(audio).resolve(strict=True), Path(output).resolve())
    meta = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
        "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "json", str(visual)]))
    backend = "soulx" if visual.suffix.lower() in {".jpg", ".jpeg", ".png"} else "musetalk"
    if speech_eyes and backend != "musetalk":
        raise ValueError("Speech-driven eyes require a motion donor.")
    if type(conditioning_delay_frames) is not int or abs(conditioning_delay_frames) > 3:
        raise ValueError("Use an integer conditioning delay between -3 and 3 native frames.")
    if conditioning_delay_frames and backend != "musetalk":
        raise ValueError("Conditioning delay requires a moving donor.")
    if not meta["streams"]:
        raise ValueError("The visual has no decodable picture.")
    if not readiness()[backend]:
        raise RuntimeError(f"Install the {backend} backend using install-avatar.sh.")
    root = model_home()
    output.parent.mkdir(parents=True, exist_ok=True)
    with (root/"gpu.lock").open("a+b") as lock, TemporaryDirectory(dir=output.parent) as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        movie = Path(tmp)/"picture.mp4"
        runtime = root/backend
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                   NUMBA_CACHE_DIR=str(root/"cache/numba"), HF_HOME=str(root/"cache/huggingface"),
                   MPLCONFIGDIR=str(root/"cache/matplotlib"), TORCH_HOME=str(root/"cache/torch"),
                   PYTHONDONTWRITEBYTECODE="1", OMP_NUM_THREADS="4", TOKENIZERS_PARALLELISM="false")
        result = subprocess.run([str(runtime/"venv/bin/python"), "-B", str(Path(__file__).resolve()),
                                 backend, str(visual), str(audio), str(movie),
                                 str(conditioning_delay_frames), str(int(speech_eyes))], env=env)
        if result.returncode:
            detail = movie.with_suffix(".error.txt")
            raise RuntimeError(detail.read_text() if detail.exists()
                               else f"{backend} inference failed. See the local job log.")
        subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-i",str(movie),"-f","null","-"],check=True)
        if speech_eyes:
            movie.with_suffix(".eyes.json").replace(output.with_suffix(".eyes.json"))
        movie.replace(output)
    return output


def encoder(path, width, height, fps, pix_fmt):
    return subprocess.Popen(["ffmpeg","-nostdin","-v","error","-f","rawvideo","-pix_fmt",pix_fmt,
        "-s",f"{width}x{height}","-r",str(fps),"-i","pipe:0","-an","-c:v","libx264",
        "-threads","3","-preset","fast","-crf","16","-pix_fmt","yuv420p",str(path)],stdin=subprocess.PIPE)


def portrait(visual, audio, output, models):
    import numpy as np
    import librosa
    from collections import deque
    from PIL import Image, ImageOps
    import flash_head.src.pipeline.flash_head_pipeline as pipeline
    from flash_head.inference import get_pipeline, get_base_data, get_infer_params, get_audio_embedding, run_pipeline
    pipeline.COMPILE_MODEL = pipeline.COMPILE_VAE = False
    model = get_pipeline(1, str(models/"SoulX-FlashHead-1_3B"), "lite", str(models/"wav2vec2-base-960h"))
    crop = output.parent/"portrait.png"
    with Image.open(visual) as src:
        image = ImageOps.exif_transpose(src).convert("RGB")
        side = min(image.size)
        left = (image.width-side)//2
        image.crop((left,0,left+side,side)).save(crop)
    get_base_data(model, str(crop), 42, False)
    cfg = get_infer_params()
    rate, fps = cfg["sample_rate"], cfg["tgt_fps"]
    overlap = cfg["motion_frames_num"]
    chunk = (cfg["frame_num"]-overlap)*rate//fps
    pcm,_ = librosa.load(str(audio),sr=rate,mono=True)
    remaining = round(len(pcm)*fps/rate)
    pcm = np.pad(pcm,(0,(-len(pcm))%chunk))
    history = rate*cfg["cached_audio_duration"]
    samples = deque([0.0]*history,maxlen=history)
    end = cfg["cached_audio_duration"]*fps
    with encoder(output,cfg["width"],cfg["height"],fps,"rgb24") as ff:
        for part in pcm.reshape(-1,chunk):
            samples.extend(part.tolist())
            features = get_audio_embedding(model,np.asarray(samples),end-cfg["frame_num"],end)
            frames = run_pipeline(model,features)[overlap:][:remaining].byte().cpu().numpy()
            ff.stdin.write(frames.tobytes())
            remaining -= len(frames)
        ff.stdin.close()
        if ff.wait() or remaining:
            raise RuntimeError("Portrait encoder returned incomplete video.")


def conditioning_indices(count, delay):
    """Map a donor frame to a conditioning chunk. Preserve the source clock at both ends."""
    return [min(max(frame - delay, 0), count - 1) for frame in range(count)]


def single_face(primary, refined, rgb, index):
    faces = primary.process(rgb).multi_face_landmarks
    if not faces:
        # The higher-detail tracker can acquire a profile that the default mesh
        # misses. Never use the retry to pick a face out of an ambiguous frame.
        faces = refined().process(rgb).multi_face_landmarks
    if not faces or len(faces) != 1:
        raise ValueError(f"Expected one clearly visible face on donor frame {index}.")
    return faces[0]


def mouth_alpha(points, width, height):
    """Keep the moving lips opaque and feather into the same donor frame."""
    import numpy as np

    left, right = points[[61, 291]]
    axis = right - left
    span = float(np.linalg.norm(axis))
    if not np.isfinite(span) or span < 1:
        raise ValueError("Cannot locate both lip corners in the donor.")
    horizontal = axis / span
    vertical = np.array([-horizontal[1], horizontal[0]])
    # Leave room for open vowels even if the reference mouth is closed.
    scale = max(span, width * .31)
    center = (left + right) / 2 + vertical * (.075 * scale)
    lips = points[[0, 17, 13, 14]] - center
    half_height = max(.35 * scale, np.abs(lips @ vertical).max() + .08 * scale)
    y, x = np.ogrid[:height, :width]
    x = x.astype(np.float32) - float(center[0])
    y = y.astype(np.float32) - float(center[1])
    across = (x * float(horizontal[0]) + y * float(horizontal[1])) / (.56 * scale)
    down = (x * float(vertical[0]) + y * float(vertical[1])) / half_height
    radius = np.sqrt(across * across + down * down)
    edge = np.clip((1.32 - radius) / .32, 0, 1)
    return edge * edge * (3 - 2 * edge)


def moving(visual, audio, output, models, conditioning_delay_frames=0, speech_eyes=False):
    import cv2
    import numpy as np
    import mediapipe as mp
    import torch
    from transformers import WhisperModel
    from musetalk.models.vae import VAE
    from musetalk.models.unet import UNet, PositionalEncoding
    from musetalk.utils.audio_processor import AudioProcessor
    from fractions import Fraction
    meta = json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0",
        "-show_entries","stream=avg_frame_rate,width,height","-of","json",str(visual)]))["streams"][0]
    rate = Fraction(meta["avg_frame_rate"])
    fps = int(rate) if rate in (24,25,30) else 25
    scale = min(1,1280/max(meta["width"],meta["height"]))
    w,h = [max(2,2*round(meta[k]*scale/2)) for k in ("width","height")]
    vae = VAE(str(models/"sd-vae"),use_float16=True)
    net = UNet(str(models/"musetalkV15/musetalk.json"),str(models/"musetalkV15/unet.pth"),use_float16=True,device="cuda")
    pe = PositionalEncoding().half().cuda()
    whisper = WhisperModel.from_pretrained(models/"whisper").half().cuda().eval()
    processor = AudioProcessor(str(models/"whisper"))
    features,samples = processor.get_audio_feature(str(audio))
    chunks = processor.get_whisper_chunk(features,"cuda",torch.float16,whisper,samples,fps=fps)
    if conditioning_delay_frames:
        chunks = chunks[conditioning_indices(len(chunks), conditioning_delay_frames)]
    decode = ["ffmpeg","-nostdin","-v","error","-protocol_whitelist","file","-noautorotate",
              "-i",str(visual),"-map","0:v:0","-an","-vf",f"fps={fps},scale={w}:{h}",
              "-frames:v",str(len(chunks)),"-threads","2","-f","rawvideo","-pix_fmt","bgr24","pipe:1"]
    tracks = None
    if speech_eyes:
        import speech_eyes as eyes
        mono = output.with_suffix(".eyes.wav")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(audio),
                        "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(mono)], check=True)
        events = eyes.timeline(mono)
        if events["blinks"] or events["gaze"]:
            tracks = eyes.prepare(decode, w, h, len(chunks))
        events["applied"] = tracks is not None
        output.with_suffix(".eyes.json").write_text(json.dumps(events))
    offset = None
    with ExitStack() as trackers, subprocess.Popen(decode,stdout=subprocess.PIPE) as source, encoder(output,w,h,fps,"bgr24") as ff:
        mesh = trackers.enter_context(mp.solutions.face_mesh.FaceMesh(max_num_faces=2))
        refined_mesh = None
        def refined():
            nonlocal refined_mesh
            if refined_mesh is None:
                refined_mesh = trackers.enter_context(mp.solutions.face_mesh.FaceMesh(max_num_faces=2, refine_landmarks=True))
            return refined_mesh
        try:
            for i in range(0,len(chunks),4):
                batch = chunks[i:i+4]
                frames, boxes, latents = [], [], []
                for index in range(i,i+len(batch)):
                    buf = source.stdout.read(w*h*3)
                    if len(buf)!=w*h*3:
                        raise ValueError("Donor ends before narration. Supply a continuous shot covering the full duration.")
                    frame = np.frombuffer(buf,dtype=np.uint8).reshape(h,w,3).copy()
                    face = single_face(mesh, refined, cv2.cvtColor(frame,cv2.COLOR_BGR2RGB), index)
                    points = np.array([(p.x*w,p.y*h) for p in face.landmark])
                    lo,hi = points.min(0),points.max(0)
                    pad = .06*(hi-lo)
                    x,y,X,Y = np.r_[lo-pad,hi+pad].astype(int).clip([0,0,0,0],[w,h,w,h])
                    if min(X-x,Y-y)<32:
                        raise ValueError(f"Face too small on donor frame {index}.")
                    crop = cv2.resize(frame[y:Y,x:X],(256,256),interpolation=cv2.INTER_LANCZOS4)
                    latents.append(vae.get_latents_for_unet(crop))
                    frames.append(frame)
                    boxes.append((x,y,X,Y,points - [x,y]))
                pred = net.model(torch.cat(latents).half(),torch.tensor([0],device="cuda"),
                    encoder_hidden_states=pe(batch.half().cuda())).sample
                for index, (frame, (x,y,X,Y,points), face) in enumerate(zip(frames,boxes,vae.decode_latents(pred)), i):
                    width,height = X-x,Y-y
                    face = cv2.resize(face.astype(np.float32),(width,height))
                    alpha = mouth_alpha(points, width, height)
                    roi = frame[y:Y,x:X]
                    ring = (alpha>.05)&(alpha<.35)
                    if ring.any():
                        delta = np.median(roi[ring]-face[ring],axis=0).clip(-12,12)
                        offset = delta if offset is None else offset+.25*(delta-offset)
                        face += offset
                    a = alpha[...,None]
                    roi[:] = np.clip(face*a+roi*(1-a),0,255).astype(np.uint8)
                    if tracks is not None:
                        eyes.animate(frame, tracks[index], index / fps, events)
                    ff.stdin.write(frame.tobytes())
        finally:
            source.stdout.close()
            ff.stdin.close()
        if source.wait() or ff.wait():
            raise RuntimeError("Continuous donor decoding or encoding failed.")


if __name__ == "__main__":
    backend = sys.argv[1]
    root = model_home()/backend
    sys.path.insert(0,str(root/"code"))
    os.chdir(root/"code")
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("An NVIDIA CUDA GPU is required for avatar inference.")
    torch.set_num_threads(4)
    torch.manual_seed(42)
    try:
        with torch.inference_mode():
            visual, audio, output = map(Path, sys.argv[2:5])
            if backend == "soulx":
                portrait(visual, audio, output, root/"models")
            else:
                delay = int(sys.argv[5]) if len(sys.argv) > 5 else 0
                moving(visual, audio, output, root/"models", delay, sys.argv[6:7] == ["1"])
    except ValueError as error:
        Path(sys.argv[4]).with_suffix(".error.txt").write_text(str(error)[:300])
        raise
