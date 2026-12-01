"""Write timed, plain-text caption cues as UTF-8 SubRip."""

import html


def timestamp(seconds):
    whole, millis = divmod(round(seconds * 1000), 1000)
    hours, remainder = divmod(whole, 3600)
    minutes, whole = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{whole:02},{millis:03}"


def srt(cues, *, for_burn=False):
    blocks = []
    for index, cue in enumerate(cues, 1):
        text = html.escape(" ".join(cue["text"].split()), quote=False)
        if for_burn:
            # libass interprets override sequences even inside plain SubRip cues.
            text = text.replace("\\", "＼").replace("{", "｛").replace("}", "｝")
        interval = f"{timestamp(cue['start'])} --> {timestamp(cue['end'])}"
        blocks.append(f"{index}\n{interval}\n{text}\n\n")
    return "".join(blocks)
