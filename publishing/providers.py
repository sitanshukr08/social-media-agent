"""A bounded provider step. All externally visible commits have recovery checkpoints."""
import os
import re

from .wire import ProviderError, checked, request, trusted_url


def graph():
    version = os.getenv("META_GRAPH_VERSION", "v25.0")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+", version):
        raise ValueError("Invalid Graph API version")
    return "https://graph.facebook.com/" + version


class Providers:
    def __init__(self, send=request):
        self.send = send

    def advance(self, r, media, token, save):
        if r["provider"] == "youtube":
            self.youtube(r, media, token, save)
        else:
            self.instagram(r, media, token, save)

    def youtube(self, r, media, token, save):
        auth = {"Authorization": "Bearer " + token}
        size = r["size"]
        if not r.get("session"):
            headers, _ = checked(self.send("POST", "https://www.googleapis.com/upload/youtube/v3/videos"
                "?uploadType=resumable&part=snippet,status", headers={**auth, "X-Upload-Content-Length": str(size),
                "X-Upload-Content-Type": "video/mp4"}, payload={"snippet": {"title": r["title"],
                "description": r["caption"]}, "status": {"privacyStatus": r["visibility"]}}))
            session = trusted_url(headers.get("location", ""), {"www.googleapis.com", "youtube.googleapis.com"})
            save(session=session, status="uploading")
        session = r["session"]
        probe = self.send("PUT", session, headers={**auth, "Content-Length": "0",
                          "Content-Range": f"bytes */{size}"}, body=b"")
        if probe[0] != 308:
            self.youtube_result(probe, save)
            return
        reported = probe[1].get("range")
        match = re.fullmatch(r"bytes=0-(\d+)", reported or "")
        if reported and not match:
            raise ProviderError("Invalid acknowledged upload range")
        start = int(match[1]) + 1 if match else 0
        if start >= size:
            raise ProviderError("Awaiting provider completion; probe again")
        media.seek(start)
        chunk = media.read(8 * 1024 * 1024)
        reply = self.send("PUT", session, headers={**auth, "Content-Type": "video/mp4",
                          "Content-Range": f"bytes {start}-{start + len(chunk) - 1}/{size}"}, body=chunk)
        if reply[0] != 308:
            self.youtube_result(reply, save)

    @staticmethod
    def youtube_result(reply, save):
        if reply[0] in (404, 410):
            save(status="unknown")
            return
        _, data = checked(reply)
        video_id = data.get("id")
        save(status="published" if video_id else "unknown", remote_id=video_id)

    def instagram(self, r, media, token, save):
        auth = {"Authorization": "Bearer " + token}
        base = graph()
        if not r.get("container_id"):
            _, data = checked(self.send("POST", f"{base}/{r['account_id']}/media", headers=auth,
                                form={"media_type": "REELS", "upload_type": "resumable", "caption": r["caption"]}))
            uri = trusted_url(data.get("uri", ""), {"rupload.facebook.com"})
            container = str(data.get("id", ""))
            if not container.isdigit():
                raise ProviderError("Missing upload container")
            save(container_id=container, upload_uri=uri, status="container_ready")
        if r["status"] == "container_ready":
            save(status="processing")
            checked(self.send("POST", r["upload_uri"], headers={"Authorization": "OAuth " + token,
                    "offset": "0", "file_size": str(r["size"]), "Content-Length": str(r["size"]),
                    "Content-Type": "application/octet-stream"}, body=media))
            return
        _, data = checked(self.send("GET", f"{base}/{r['container_id']}?fields=status_code", headers=auth))
        status = data.get("status_code")
        if status == "PUBLISHED":
            save(status="published")
        elif status in ("ERROR", "EXPIRED"):
            save(status="unknown" if r["status"] == "committing" else "failed_before_publish")
        elif status == "FINISHED" and r["status"] != "committing":
            save(status="committing")
            _, data = checked(self.send("POST", f"{base}/{r['account_id']}/media_publish", headers=auth,
                                       form={"creation_id": r["container_id"]}))
            if data.get("id"):
                save(status="published", remote_id=str(data["id"]))
