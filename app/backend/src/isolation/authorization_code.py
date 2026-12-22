"""One manual HTTPS callback and one S256 exchange per isolated CLI login."""

import base64
import hashlib
import hmac
import re
from urllib.parse import parse_qs, urlsplit

from db import Fault
from personal_connections.profiles import validate_link

from .egress import allow


def unique(data):
    try:
        values = parse_qs(
            data,
            keep_blank_values=True,
            max_num_fields=16,
            strict_parsing=True,
            errors="strict",
        )
    except ValueError:
        raise Fault("LOGIN_REQUIRED", 403) from None
    allow(all(len(item) == 1 and item[0] for item in values.values()))
    return {name: item[0] for name, item in values.items()}


class AuthorizationCode:
    """Adapters own provider fields, client registration, scopes and token routes."""

    def __init__(self, spec, url):
        validate_link(spec.id, url, None)
        auth = unique(urlsplit(url).query)
        allow(
            spec.login_redirect
            and auth.get("redirect_uri") == spec.login_redirect
            and auth.get("response_type") == "code"
            and auth.get("client_id")
            and re.fullmatch(r"[a-zA-Z0-9_-]{22,128}", auth["state"])
        )
        self.check_request(auth)
        self.redirect = spec.login_redirect
        self.client = auth["client_id"]
        self.challenge = auth["code_challenge"]
        self.state = auth["state"]
        self.code = None
        self.consumed = False

    def check_request(self, auth):
        """Require an explicit provider policy before showing a login URL."""
        raise NotImplementedError

    def complete(self, response):
        allow(
            self.state
            and isinstance(response, str)
            and re.fullmatch(r"[!-~]{1,8192}", response)
            and "#" not in response
            and "\\" not in response
        )
        base, _, fields = response.partition("?")
        allow(base == self.redirect)
        data = unique(fields)
        allow(
            "error" not in data
            and data.get("state", "").isascii()
            and hmac.compare_digest(data.get("state", ""), self.state or "")
            and re.fullmatch(r"[A-Za-z0-9./_~+-]{1,4096}", data.get("code", ""))
        )
        self.check_extra({k: v for k, v in data.items() if k not in ("code", "state")})
        self.state = None
        self.code = data["code"]
        return self.code

    def check_extra(self, fields):
        allow(not fields)

    def consume(self, fields):
        verifier = fields.get("code_verifier", "")
        allow(
            not self.consumed
            and self.code
            and fields.get("redirect_uri") == self.redirect
            and fields.get("client_id") == self.client
            and fields.get("code", "").isascii()
            and hmac.compare_digest(fields.get("code", ""), self.code)
            and re.fullmatch(r"[a-zA-Z0-9._~-]{43,128}", verifier)
        )
        proof = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
            .rstrip(b"=")
            .decode("ascii")
        )
        allow(hmac.compare_digest(self.challenge, proof))
        self.consumed = True
        self.code = None
