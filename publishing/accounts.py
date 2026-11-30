"""Interactive connection only. Secrets and refresh credentials belong in the OS vault."""
import getpass
import hashlib
import json
import os
import secrets
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

from .providers import graph
from .wire import ProviderError, checked, request

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]


class Accounts:
    def __init__(self, root):
        self.service = "social-media-agent/" + hashlib.sha256(os.fsencode(root)).hexdigest()

    @staticmethod
    def vault():
        import keyring
        from keyring.core import recommended
        backend = keyring.get_keyring()
        # Select only native credential stores. Fail closed on plaintext/file backends.
        if backend.__class__.__module__ == "keyring.backends.chainer":
            backend = next((b for b in backend.backends if Accounts.native(b)), None)
        if backend is None or not Accounts.native(backend) or not recommended(backend):
            raise RuntimeError("Configure an OS credential store for publishing")
        return backend

    @staticmethod
    def native(backend):
        return backend.__class__.__module__ in {"keyring.backends.Windows", "keyring.backends.macOS",
                                                 "keyring.backends.SecretService", "keyring.backends.libsecret"}

    def read(self, provider):
        raw = self.vault().get_password(self.service, provider)
        if not raw:
            raise ValueError("Connect this provider first")
        return json.loads(raw)

    def write(self, provider, data):
        self.vault().set_password(self.service, provider, json.dumps(data))

    def account(self, provider):
        return self.read(provider)["id"]

    def connect(self, provider):
        if provider == "youtube":
            from google_auth_oauthlib.flow import InstalledAppFlow
            flow = InstalledAppFlow.from_client_secrets_file(os.environ["GOOGLE_CLIENT_SECRETS"], SCOPES,
                                                             autogenerate_code_verifier=True)
            cred = flow.run_local_server(host="127.0.0.1", port=0, access_type="offline", prompt="consent",
                                         authorization_prompt_message=None)
            if not cred.refresh_token:
                raise ProviderError("Google did not grant offline access")
            _, data = checked(request("GET", "https://www.googleapis.com/youtube/v3/channels?part=id&mine=true",
                                      headers={"Authorization": "Bearer " + cred.token}))
            items = data.get("items", [])
            if len(items) != 1:
                raise ProviderError("Connect one YouTube channel")
            record = {"id": items[0]["id"], "credential": json.loads(cred.to_json())}
        elif provider == "instagram":
            record = self.meta_connect()
        else:
            raise ValueError("Unsupported provider")
        self.write(provider, record)
        return record["id"]

    @staticmethod
    def meta_connect():
        app, secret, config, redirect, page = (os.environ["META_" + k] for k in
                  ("APP_ID", "APP_SECRET", "CONFIG_ID", "REDIRECT_URI", "PAGE_ID"))
        target = urlsplit(redirect)
        if target.scheme != "https" or not target.hostname or target.query or target.fragment or not page.isdigit():
            raise ValueError("Configure a registered HTTPS redirect and numeric Page ID")
        state = secrets.token_urlsafe(32)
        base = graph()
        webbrowser.open("https://www.facebook.com/" + base.rsplit("/", 1)[1] + "/dialog/oauth?" +
                        urlencode(dict(client_id=app, config_id=config, redirect_uri=redirect,
                                       state=state, response_type="code")))
        result = urlsplit(getpass.getpass("Paste the complete redirected URL (hidden): "))
        params = parse_qs(result.query)
        if (result[:3] != target[:3] or params.get("state") != [state] or len(params.get("code", [])) != 1):
            raise ValueError("Invalid OAuth callback")
        endpoint = base + "/oauth/access_token"
        _, short = checked(request("POST", endpoint, form=dict(client_id=app, client_secret=secret,
                               redirect_uri=redirect, code=params["code"][0])))
        _, long = checked(request("POST", endpoint, form=dict(client_id=app, client_secret=secret,
                        grant_type="fb_exchange_token", fb_exchange_token=short["access_token"])))
        _, info = checked(request("GET", f"{base}/{page}?fields=access_token,instagram_business_account",
                                  headers={"Authorization": "Bearer " + long["access_token"]}))
        ig_id = str((info.get("instagram_business_account") or {}).get("id", ""))
        if not ig_id.isdigit() or not info.get("access_token"):
            raise ProviderError("Select a Page linked to an eligible Instagram professional account")
        return {"id": ig_id, "page": page, "token": info["access_token"]}

    def token_for(self, provider, expected):
        data = self.read(provider)
        if data["id"] != expected:
            raise ValueError("Connected account changed; review the destination")
        if provider == "instagram":
            return data["token"]
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        cred = Credentials.from_authorized_user_info(data["credential"])
        if not cred.valid:
            try:
                cred.refresh(Request())
            except Exception:
                raise ProviderError("Google refresh failed; reconnect the same channel") from None
            data["credential"] = json.loads(cred.to_json())
            self.write(provider, data)
        return cred.token
