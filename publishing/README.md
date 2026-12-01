# Publish an approved local export

This optional package connects a single trusted operator's desktop to YouTube Data API v3 and the Instagram Graph API with Facebook Login for Business. Export and play the MP4 locally first. Installing, connecting, previewing and approving each leave the media on disk. Only the publish command sends media.

## Connect a destination

In a virtual environment, run `python -m pip install -r publishing/requirements.txt`. Configure a native credential store (Windows Credential Manager, macOS Keychain, Linux Secret Service/libsecret). Use a separate OS account for each operator. Keep the state directory in private local storage outside the checkout, with owner-only filesystem permissions or a private inherited Windows ACL. It contains the complete approved videos, captions, identifiers and sensitive upload-session URLs. Keep it across restarts. Do not serve, sync or commit it.

**YouTube.** Enable YouTube Data API v3 in your Google Cloud project, configure the OAuth consent screen and applicable test users, then create a Desktop OAuth client. Set `GOOGLE_CLIENT_SECRETS` to its private local JSON file path. Run `python -m publishing connect youtube` and select the intended channel in the browser. The loopback redirect uses an ephemeral local port. The client requests offline access for upload and channel identification, stores credentials in the OS vault and refreshes expired access tokens. External apps using sensitive scopes may require Google OAuth verification. Testing-mode refresh grants can expire. Reconnect the same channel after revocation. [Google OAuth setup](https://developers.google.com/youtube/registering_an_application) · [Desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app) · [Upload visibility](https://developers.google.com/youtube/data/reference/videos/insert)

**Instagram.** Configure the Instagram API with Facebook Login for Business. Link an eligible Business or Creator account to a Facebook Page and grant the operator content creation access. In the Meta app, create a business login configuration issuing a user access token with `pages_show_list`, `pages_read_engagement`, `instagram_basic` and `instagram_content_publish`. Register a private HTTPS callback under your control. It must preserve the query for the operator to copy, and avoid logging query strings or forwarding them to third parties. Configure `META_APP_ID`, `META_APP_SECRET`, `META_CONFIG_ID`, `META_PAGE_ID` and `META_REDIRECT_URI` privately. The default API version is v25.0. Set `META_GRAPH_VERSION` to another supported version if required. Run `python -m publishing connect instagram`, authorize the Page, then paste the complete callback URL at the hidden prompt. The app checks state and redirect, exchanges the short-lived token, resolves the linked IG ID and saves the Page grant in the vault. An expired, revoked or re-scoped Page grant needs a new connection. For external users, configure Live mode, obtain Advanced Access through App Review and complete Meta business verification where required. App roles/test accounts suffice for development under Meta's eligibility rules. [Facebook Login for Business](https://developers.facebook.com/docs/facebook-login/facebook-login-for-business/) · [Instagram content publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/) · [Access tokens](https://developers.facebook.com/docs/facebook-login/guides/access-tokens/)

## Review and publish

Use a stable job ID throughout. For a local exporter result, the sequence is:

```sh
python -m publishing preview youtube example-job ./reel.mp4 --title "Example" --caption "Description"
# Play the returned local path. Review the provider, account_id, visibility and metadata.
python -m publishing approve youtube example-job PREVIEW_ID_FROM_ABOVE
python -m publishing publish youtube example-job
python -m publishing status youtube example-job
```

YouTube defaults to private. Unlisted and public require choosing the visibility at preview time and approving that exact preview. Instagram has one public publishing mode. Its caption is sent as Reel text; title is only a local review label. The preview snapshots the bytes, hashes them and assigns a fresh ID each time. Editing the original file cannot silently change the approved upload. To use new bytes or metadata, run preview and approve again before submission. Supply a persistent custom location with `python -m publishing --state-dir PATH ...` consistently on every command, including connect.

The Python integration is `Publisher(state_dir)`. Call `preview(job_id, provider, media_path, title=..., caption=..., visibility=...)`, show the result, call `approve(job_id, provider, preview_id)` only on explicit operator approval, then `publish(job_id, provider)` on the publish action. `status(job_id, provider)` only reads local state. This interface is for trusted local callers. A web app must authenticate operators, enforce job ownership and protect approval/publish actions against cross-site requests. Creating or scheduling a Reel does not grant approval. n8n is optional.

## Recovery

Repeat **publish on the same job** to advance a pending transfer, allowing backoff after transient failures. Space Instagram processing checks about a minute apart. One local SQLite writer serializes publish attempts. If another process is busy, retry later. While a job is in flight keep its state, approved media and account connection together.

* YouTube saves the resumable session before the first media byte. Each step asks Google for the accepted offset and transfers up to 8 MiB from there. After a lost final acknowledgement it probes that session. A confirmed upload stores the video ID. When the session has expired or a success response lacks the ID, the job becomes `unknown`. Check the channel in Studio before taking further action. Here `published` means YouTube accepted the upload with the selected visibility; transcoding may still be in progress. [Google resumable upload protocol](https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol)
* Instagram saves the container and private upload address before sending the file. It polls that container after an interrupted transfer. Only FINISHED allows one publish request. The client checkpoints `committing` before that request and only queries the existing container thereafter. PUBLISHED confirms success even if the media ID was lost; the container ID is retained. If the process died immediately before issuing the commit, the same conservative rule applies. A container that stays FINISHED needs operator reconciliation. An expired/error container before commit allows a fresh local preview and approval. After commit the outcome is unknown.
* Inspect the provider account for ambiguous jobs. Preserve its record. Never create a replacement just because an acknowledgement was lost. A new job ID or a separate state directory has its own approval history and cannot deduplicate a remote post from a previous job.

## Test boundary

Run `python -m unittest -v test_publishing publishing.test_wire`. The tests exercise persistent state with scripted provider responses and synthetic bytes. They require no credentials or outbound calls. A permitted live acceptance test still requires a registered app, eligible account and operator-approved media. Instagram's final action creates a public Reel.
