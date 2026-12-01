# Social Media Agent

Prepare a private 15-second vertical Reel from a local visual and a finished narration. The command produces a reviewable MP4 without connecting to a social account. This first contribution covers the last step before a collaborator reviews a cut.

## Production studio

The local studio keeps an episode library. Reopen a cut, duplicate it as a draft, review the script, render with recorded or synthesized narration, and download the finished MP4 with subtitles and a review note. See the [studio setup and API](STUDIO.md).

## Make a cut

Install Python 3.10 or newer and FFmpeg 4.4 or newer with ffprobe, libx264 and AAC. Both executables must be on PATH. From the checkout, run:

```sh
python reel.py "portrait.png" "narration.wav" "outputs/first-cut.mp4"
```

Supply a PNG or JPEG to hold a still portrait, or an MP4 or MOV for existing motion. Use a mono or stereo 8 to 192 kHz PCM WAV of up to 15 seconds. A WAV exported by a local voice studio works the same as a microphone recording. Use a voice and visual you have permission to use together. Personal references and generated media belong outside the repository or in the ignored outputs directory.

The export fits the complete visual inside 1080 × 1920 with black padding, plays motion at its original speed, holds the last frame of short videos and ends at 15 seconds. Its only audio track is the supplied narration. Short narration receives silence at the end. Output is 30 fps H.264 with AAC audio. Existing output paths are protected. A temporary file in the destination directory is validated before publication, so the destination filesystem must support hard links (e.g. NTFS, ext4 or APFS).

A still remains still. For an animated or lip-synced presenter, supply that finished motion video. You can use this command without a model, account, GPU or network connection.

## Try it with generated fixtures

```sh
ffmpeg -f lavfi -i testsrc2=size=320x180:rate=30 -t 2 -c:v libx264 demo-motion.mp4
ffmpeg -f lavfi -i sine=frequency=440:duration=3 -ar 16000 -c:a pcm_s16le demo-narration.wav
python reel.py demo-motion.mp4 demo-narration.wav outputs/demo.mp4
ffprobe -v error -show_streams outputs/demo.mp4
```

Play the result locally. The test pattern moves for two seconds, then holds. The tone lasts three seconds. These commands create local fixture files; run them in a scratch directory or keep the inputs out of commits.

## Contribute and test

Work on a feature branch, keep changes scoped and open a pull request with the commands you ran. From the checkout run:

```sh
python -m unittest -v
```

Tests create temporary fixtures, invoke the CLI, decode a complete output, check that approved audio replaced source audio, and exercise the still, moving-video, failure and overwrite cases. The GitHub workflow runs the same suite on Linux.
