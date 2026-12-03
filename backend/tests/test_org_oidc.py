import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from allauth.socialaccount.models import SocialApp
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.sessions.backends.signed_cookies import SessionStore

from api.utils import org_oidc
from api.utils.sso import get_org_provider_meta, org_provider_id
from api.views import sso


@pytest.mark.parametrize(("provider_type", "issuer_path"), [
    ("authentik", "/application/o/libreseal/"),
    ("keycloak", "/realms/libreseal"),
])
def test_org_oidc_authorize_and_verify_token(provider_type, issuer_path, rf, monkeypatch):
    issuer = f"https://sso.example.com{issuer_path}"
    metadata = get_org_provider_meta(provider_type)
    config = {"issuer": issuer, "client_id": "libreseal"}
    provider = SimpleNamespace(provider_type=provider_type, id="first", config=config)
    other = SimpleNamespace(provider_type=provider_type, id="second", config=config)
    identity_provider = org_provider_id(provider, metadata)
    assert identity_provider != org_provider_id(other, metadata)
    discovery = {
        "issuer": issuer,
        "authorization_endpoint": "https://sso.example.com/authorize",
        "token_endpoint": "https://sso.example.com/token",
        "jwks_uri": "https://sso.example.com/keys",
    }
    monkeypatch.setattr("api.utils.sso.get_org_sso_config", lambda key: (provider, config))
    monkeypatch.setattr(sso, "discover_org_oidc", lambda url: discovery)
    request = rf.get("/auth/sso/org/first/authorize/")
    request.session = SessionStore()
    redirect = sso.OrgSSOAuthorizeView().get(request, provider.id)
    params = parse_qs(urlparse(redirect.url).query)
    assert params["client_id"] == ["libreseal"]
    assert params["code_challenge_method"] == ["S256"]
    assert params["nonce"] == [request.session["sso_nonce"]]
    assert params["redirect_uri"][0].endswith(f"/api/auth/callback/org-{provider_type}")

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk["kid"] = "fixture-key"
    monkeypatch.setattr(org_oidc, "oidc_json", lambda *args: {"keys": [jwk]})
    now = int(time.time())
    claims = {
        "iss": issuer, "aud": "libreseal", "sub": "fixture-user",
        "nonce": params["nonce"][0], "email": "alice@example.com", "email_verified": True,
        "iat": now, "exp": now + 60,
    }
    app = SocialApp(provider="openid_connect", provider_id=identity_provider, client_id="libreseal")

    def id_token():
        return {"id_token": jwt.encode(claims, key, algorithm="RS256", headers={"kid": jwk["kid"]})}

    login = org_oidc.org_oidc_login(request, app, discovery, id_token())
    assert login.account.provider == identity_provider
    assert login.account.uid == claims["sub"]
    assert login.user.email == claims["email"]

    claims["email_verified"] = False
    with pytest.raises(ValueError, match="verify the user's email"):
        org_oidc.org_oidc_login(request, app, discovery, id_token())


def test_org_oidc_rejects_untrusted_private_hosts(settings, monkeypatch):
    settings.APP_HOST = "self"
    settings.ORG_SSO_TRUSTED_HOSTS = set()
    monkeypatch.setattr(org_oidc.socket, "getaddrinfo", lambda *a, **k: [
        (2, 1, 6, "", ("127.0.0.1", 443)),
    ])
    with pytest.raises(ValueError, match="restricted network"):
        org_oidc.oidc_json("GET", "https://sso.example.com/realm")
