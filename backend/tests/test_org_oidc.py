import time
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from allauth.socialaccount.models import SocialApp
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.sessions.backends.signed_cookies import SessionStore

from api.utils import org_oidc
from api.utils.sso import get_org_provider_meta, org_oidc_session_proof, org_provider_id
from api.views import sso


@pytest.mark.parametrize(("provider_type", "issuer_path"), [
    ("authentik", "/application/o/libreseal/"),
    ("keycloak", "/realms/libreseal"),
])
@pytest.mark.parametrize("requires_totp", [False, True])
def test_org_oidc_authorize_and_verify_token(
    provider_type, issuer_path, requires_totp, rf, monkeypatch
):
    issuer = f"https://sso.example.com{issuer_path}"
    metadata = get_org_provider_meta(provider_type)
    config = {
        "issuer": issuer,
        "client_id": "libreseal",
        "client_secret": "fixture-secret",
    }
    provider = SimpleNamespace(
        provider_type=provider_type, id="first", organisation_id="org-1", config=config,
    )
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

    callback = rf.get("/callback/", {"code": "test-code", "state": params["state"][0]})
    callback.session = request.session
    monkeypatch.setattr(sso, "_get_or_create_org_oidc_social_app", lambda *args: app)
    monkeypatch.setattr(sso, "login", Mock())
    monkeypatch.setattr(sso, "user_has_active_totp", lambda user: requires_totp)
    monkeypatch.setattr(sso, "OrganisationSSOProvider", Mock())
    sso.OrganisationSSOProvider.objects.get.return_value = provider
    monkeypatch.setattr(
        sso, "_complete_login_bypassing_allauth", lambda *args, **kwargs: login.user
    )
    login.user.userId = "fixture-user"
    monkeypatch.setattr(sso, "_post_login_redirect_path", lambda *args: "/")
    exchange = Mock(return_value={**id_token(), "access_token": "fixture-token"})
    monkeypatch.setattr(sso, "oidc_json", exchange)

    response = sso.SSOCallbackView().get(callback, f"org-{provider_type}")

    assert exchange.call_args.kwargs["data"]["code_verifier"]
    if requires_totp:
        assert response.url.endswith("/login/mfa")
        assert callback.session["mfa_pending_sso_provider_id"] == org_oidc_session_proof(provider)
    else:
        assert response.url.endswith("/")
        assert callback.session["auth_sso_provider_id"] == org_oidc_session_proof(provider)

    claims["email_verified"] = False
    request.session["sso_nonce"] = claims["nonce"]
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



def test_org_oidc_callback_reuses_existing_social_app(monkeypatch):
    provider = SimpleNamespace(pk="config-1", provider_type="keycloak")
    config = {"provider_id": "org-keycloak:fixture-namespace", "client_id": "libreseal"}
    providers = Mock()
    monkeypatch.setattr(sso, "OrganisationSSOProvider", providers)
    monkeypatch.setattr(sso.transaction, "atomic", nullcontext)
    app = SocialApp()
    apps = Mock()
    apps.objects.filter.return_value.order_by.return_value.first.return_value = app
    monkeypatch.setattr(sso, "SocialApp", apps)

    assert sso._get_or_create_org_oidc_social_app(provider, config) is app

    providers.objects.select_for_update.return_value.get.assert_called_once_with(pk="config-1")
    apps.objects.filter.assert_called_once_with(provider="openid_connect", **config)
    apps.objects.filter.return_value.order_by.assert_called_once_with("pk")
    apps.objects.create.assert_not_called()
