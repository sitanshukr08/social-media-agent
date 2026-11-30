"""One HTTP attempt, with redacted errors and no cross-host redirects."""
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class ProviderError(RuntimeError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def trusted_url(url, hosts):
    u = urlsplit(url)
    if u.scheme != "https" or u.hostname not in hosts or u.username or u.password or u.port not in (None, 443):
        raise ProviderError("Unexpected provider upload location")
    return url


def request(method, url, *, headers=None, form=None, payload=None, body=None):
    h = dict(headers or {})
    if form is not None:
        body = urlencode(form).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    if payload is not None:
        body = json.dumps(payload).encode()
        h["Content-Type"] = "application/json"
    try:
        res = build_opener(NoRedirect()).open(Request(url, data=body, headers=h, method=method), timeout=45)
    except HTTPError as exc:
        res = exc
    except (OSError, URLError):
        raise ProviderError("Provider connection interrupted; resume the same job") from None
    with res:
        data = res.read(1024 * 1024)
        try:
            result = json.loads(data) if data else {}
        except (ValueError, UnicodeError):
            result = {}
        return res.code, {k.lower(): v for k,v in res.headers.items()}, result


def checked(response):
    code, headers, data = response
    if code < 200 or code >= 300 or not isinstance(data, dict):
        raise ProviderError(f"Provider returned HTTP {code}; check connection, eligibility or quota")
    return headers, data
