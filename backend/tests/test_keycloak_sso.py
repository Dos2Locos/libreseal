from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

import jwt
import pytest
from allauth.socialaccount.providers.oauth2.views import OAuth2Error
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.sessions.middleware import SessionMiddleware

from api.views import sso


ISSUER = "https://sso.example.com/realms/team"
DISCOVERY = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
    "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
    "userinfo_endpoint": f"{ISSUER}/protocol/openid-connect/userinfo",
    "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
}


@pytest.fixture
def keycloak_config(settings, monkeypatch):
    settings.APP_HOST = "self"
    settings.SOCIALACCOUNT_PROVIDERS = {
        "keycloak": {
            "APP": {
                "client_id": "libreseal",
                "secret": "test-client-secret",
                "settings": {"issuer": ISSUER},
            },
        }
    }
    monkeypatch.setattr(sso, "SSO_PROVIDER_REGISTRY", {})
    monkeypatch.setattr(sso, "_oidc_cache", {})
    sso._build_provider_registry()
    return sso.SSO_PROVIDER_REGISTRY["keycloak"]


def test_keycloak_authorize_uses_realm_discovery(keycloak_config, rf, monkeypatch):
    monkeypatch.setattr(sso, "FRONTEND_URL", "https://secrets.example.com")
    response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: DISCOVERY)

    def discover(method, url, **kwargs):
        assert method == "GET"
        assert url == f"{ISSUER}/.well-known/openid-configuration"
        return response

    monkeypatch.setattr(sso, "_safe_oidc_request", discover)
    request = rf.get("/auth/sso/keycloak/authorize/")
    SessionMiddleware(lambda req: None).process_request(request)
    redirect = sso.SSOAuthorizeView().get(request, "keycloak")

    auth_url = urlparse(redirect.url)
    params = parse_qs(auth_url.query)
    assert auth_url.path == urlparse(DISCOVERY["authorization_endpoint"]).path
    assert params["client_id"] == ["libreseal"]
    assert params["redirect_uri"] == ["https://secrets.example.com/api/auth/callback/keycloak"]
    assert params["nonce"] == [request.session["sso_nonce"]]
    assert request.session["sso_token_url"] == DISCOVERY["token_endpoint"]


def test_keycloak_validates_discovery_and_verified_email(keycloak_config, rf, monkeypatch):
    request = rf.get("/auth/sso/keycloak/callback/")
    request.session = {"sso_nonce": "request-nonce"}
    document = {**DISCOVERY, "issuer": "https://sso.example.com/realms/other"}
    response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: document)
    monkeypatch.setattr("requests.get", lambda *args, **kwargs: response)

    with pytest.raises(OAuth2Error, match="discovery issuer"):
        sso._get_adapter_instance(keycloak_config, request)

    document["issuer"] = ISSUER
    adapter = sso._get_adapter_instance(keycloak_config, request)
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda client, token: SimpleNamespace(key=signing_key.public_key()),
    )
    claims = {
        "iss": ISSUER,
        "aud": "libreseal",
        "sub": "keycloak-user",
        "email": "alice@example.com",
        "nonce": "request-nonce",
    }
    app = sso.SocialApp(provider="keycloak", client_id=keycloak_config["client_id"])
    token = SimpleNamespace()
    unverified_token = jwt.encode(claims, signing_key, algorithm="RS256")
    with pytest.raises(OAuth2Error, match="verify the user's email"):
        adapter.complete_login(request, app, token, response={"id_token": unverified_token})

    claims["email_verified"] = True
    verified_token = jwt.encode(claims, signing_key, algorithm="RS256")
    with patch.object(sso.SocialApp.objects, "on_site") as apps_on_site:
        apps_on_site.return_value.filter.return_value = []
        login = adapter.complete_login(request, app, token, response={"id_token": verified_token})
    assert login.account.provider == "keycloak"
    assert login.account.uid == claims["sub"]
    assert login.user.email == claims["email"]

    request.session["sso_nonce"] = "different-request"
    with pytest.raises(OAuth2Error, match="nonce mismatch"):
        adapter.complete_login(request, app, token, response={"id_token": verified_token})
