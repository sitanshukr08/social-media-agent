"""Local, review-first publishing for a trusted single-user application."""
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import uuid
from contextlib import closing, contextmanager

from .accounts import Accounts
from .providers import Providers


class Publisher:
    def __init__(self, state_dir, *, accounts=None, providers=None):
        self.root = Path(state_dir).expanduser().resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.accounts = accounts if accounts is not None else Accounts(self.root)
        self.providers = providers if providers is not None else Providers()

    @contextmanager
    def _locked(self):
        # Separate SQLite files let checkpoints commit while the process-wide writer
        # lock stays held over provider I/O. OS releases the lock after a crash.
        with closing(sqlite3.connect(self.root / "writer.lock", timeout=2)) as lock:
            lock.execute("BEGIN IMMEDIATE")
            with closing(sqlite3.connect(self.root / "jobs.sqlite", isolation_level=None)) as db:
                db.execute("CREATE TABLE IF NOT EXISTS jobs (job TEXT, provider TEXT, record TEXT, "
                           "PRIMARY KEY(job,provider))")
                yield db

    def connect(self, provider):
        with self._locked():
            return self.accounts.connect(provider)

    @staticmethod
    def _get(db, job, provider):
        row = db.execute("SELECT record FROM jobs WHERE job=? AND provider=?", (job, provider)).fetchone()
        if row is None:
            raise KeyError("No preview exists for this job and destination")
        return json.loads(row[0])

    @staticmethod
    def _save(db, record):
        db.execute("INSERT OR REPLACE INTO jobs VALUES (?,?,?)",
                   (record["job_id"], record["provider"], json.dumps(record)))

    @staticmethod
    def _view(record):
        # Resumable upload URLs are bearer capabilities. Keep them out of UI responses.
        return {k: v for k, v in record.items() if k not in ("session", "upload_uri")}

    def preview(self, job_id, provider, media_path, *, title, caption="", visibility=None):
        if provider not in ("youtube", "instagram") or not isinstance(job_id, str) or not job_id.strip():
            raise ValueError("A job ID and supported provider are required")
        if not isinstance(title, str) or not title.strip() or not isinstance(caption, str):
            raise ValueError("Supply a title and text caption")
        if provider == "youtube":
            visibility = "private" if visibility is None else visibility
            if visibility not in ("private", "unlisted", "public") or len(title) > 100 or len(caption.encode()) > 5000:
                raise ValueError("Invalid YouTube visibility, title or description")
        else:
            visibility = "public" if visibility is None else visibility
            if visibility != "public" or len(caption) > 2200:
                raise ValueError("Instagram requires public publishing and a caption within 2200 characters")
        with self._locked() as db:
            existing = db.execute("SELECT record FROM jobs WHERE job=? AND provider=?", (job_id, provider)).fetchone()
            if existing and json.loads(existing[0])["status"] not in ("preview", "approved", "failed_before_publish"):
                raise ValueError("This job already started publishing; inspect its status")
            account = self.accounts.account(provider)
            digest = hashlib.sha256()
            tmp = tempfile.NamedTemporaryFile(dir=self.root, suffix=".part", delete=False)
            scratch = Path(tmp.name)
            try:
                with tmp, Path(media_path).open("rb") as src:
                    for block in iter(lambda: src.read(1024 * 1024), b""):
                        digest.update(block)
                        tmp.write(block)
                size = scratch.stat().st_size
                if not size:
                    raise ValueError("Empty preview")
                snapshot = self.root / (digest.hexdigest() + ".mp4")
                scratch.replace(snapshot)
            finally:
                scratch.unlink(missing_ok=True)
            record = dict(job_id=job_id, provider=provider, account_id=account, preview_id=uuid.uuid4().hex,
                          title=title, caption=caption, visibility=visibility, path=str(snapshot), size=size,
                          sha256=digest.hexdigest(), status="preview", remote_id=None, container_id=None)
            self._save(db, record)
            return self._view(record)

    def approve(self, job_id, provider, preview_id):
        with self._locked() as db:
            record = self._get(db, job_id, provider)
            if record["preview_id"] != preview_id or record["status"] not in ("preview", "approved"):
                raise ValueError("Approval must match the current, unsubmitted preview")
            record["status"] = "approved"
            self._save(db, record)
            return self._view(record)

    def status(self, job_id, provider):
        with self._locked() as db:
            return self._view(self._get(db, job_id, provider))

    def publish(self, job_id, provider):
        with self._locked() as db:
            r = self._get(db, job_id, provider)
            if r["status"] == "preview":
                raise PermissionError("Approve the exact preview first")
            if r["status"] in ("published", "unknown", "failed_before_publish"):
                return self._view(r)
            with Path(r["path"]).open("rb") as media:
                digest = hashlib.sha256()
                for block in iter(lambda: media.read(1024 * 1024), b""):
                    digest.update(block)
                if digest.hexdigest() != r["sha256"]:
                    raise ValueError("Private snapshot changed; publishing stopped")
                media.seek(0)
                token = self.accounts.token_for(provider, r["account_id"])

                def checkpoint(**values):
                    r.update(values)
                    self._save(db, r)

                self.providers.advance(r, media, token, checkpoint)
            return self._view(r)
