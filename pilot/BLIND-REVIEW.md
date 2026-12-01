# Compare two frozen renders against the film

Prepare one local JSON manifest and pre-trim each source to the same constant-rate frames. The audio file must be the recorded master for that window. Keep the filmed reference outside both inference runs. Use the zero-based start frame in the original recording for `source_frame`. The source frame rate must match the trimmed clips. Include credits and applicable license terms in the file.

```json
{
  "credit": "Source recording and permission or attribution details",
  "cases": [{
    "reference": "film-excerpt.mp4",
    "first": "baseline.mp4",
    "second": "challenger.mp4",
    "audio": "original.wav",
    "source_frame": 240
  }]
}
```

From the repository root run `python -m pilot.blind_review /path/to/local.json /path/to/new-review`. This needs FFmpeg, FFprobe and the Python standard library. The operator supplies absolute paths or paths relative to the manifest. Inspect captions, credits and pictures before sharing a review with an authorized recipient.

Unzip `review.zip` and open `index.html` locally. Each MP4 shows the filmed reference and two generated cuts on one timeline, with one encoded copy of the specified audio. Native-rate frame controls and original frame offsets support reproducible notes. The generated sides are shuffled and balanced across cases. Fill in `ratings.csv` before comparing against `operator-key.json`, which stays outside the ZIP.

The compiler checks frame counts, cadence and audio duration. The operator still needs to verify that the start offsets and audio content match the source and that neither model saw the reference. Repeating excerpts from the same actor or shot limits how broadly a result can be used.
