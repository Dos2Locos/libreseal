"""OIDC discovery and token verification for organisation-managed providers."""

import ipaddress
import json
import os
import socket
from urllib.parse import urlsplit

import jwt
import requests
from django.conf import settings
from requests.adapters import HTTPAdapter
from requests.utils import get_environ_proxies, prepend_scheme_if_needed, select_proxy

from api.authentication.adapters.generic.provider import GenericOpenIDConnectProvider
from api.utils.network import is_ip_private


class OrganisationOpenIDConnectProvider(GenericOpenIDConnectProvider):
    id = "openid_connect"
    name = "Organisation OIDC"


class _PinnedHTTPSAdapter(HTTPAdapter):
    def __init__(self, address):
        self.address = address
        super().__init__()

    def get_connection_with_tls_context(self, request, verify, proxies=None, cert=None):
        host, tls = self.build_connection_pool_key_attributes(request, verify, cert)
        # Pin the TCP destination while leaving SNI and certificate verification
        # on the original hostname. A proxy CONNECT also uses the pinned IP.
        tls.update(server_hostname=host["host"], assert_hostname=host["host"])
        host["host"] = self.address
        proxy = select_proxy(request.url, proxies)
        manager = (
            self.proxy_manager_for(prepend_scheme_if_needed(proxy, "http"))
            if proxy
            else self.poolmanager
        )
        return manager.connection_from_host(**host, pool_kwargs=tls)


def _https_url(url):
    if not isinstance(url, str) or any(c.isspace() for c in url):
        raise ValueError("Invalid OIDC endpoint URL")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
    ):
        raise ValueError("OIDC endpoints must use HTTPS without embedded credentials")
    return parsed


def oidc_json(method, url, **kwargs):
    parsed = _https_url(url)
    hostname = parsed.hostname.encode("idna").decode("ascii")
    addresses = sorted({
        entry[4][0]
        for entry in socket.getaddrinfo(hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    }, key=lambda address: ipaddress.ip_address(address).version)

    trusted = (
        settings.APP_HOST == "self"
        and hostname.lower() in settings.ORG_SSO_TRUSTED_HOSTS
    )
    if not addresses or (
        not trusted
        and any(not ipaddress.ip_address(ip).is_global or is_ip_private(ip) for ip in addresses)
    ):
        raise ValueError("OIDC endpoint resolves to a restricted network")

    verify = os.getenv("REQUESTS_CA_BUNDLE") or os.getenv("CURL_CA_BUNDLE") or True
    headers = {"Accept": "application/json", "Host": parsed.netloc}
    with requests.Session() as session:
        session.trust_env = False  # Do not send local netrc credentials to the IdP.
        session.mount("https://", _PinnedHTTPSAdapter(addresses[0]))
        with session.request(
            method,
            url,
            headers=headers,
            proxies=get_environ_proxies(url),
            verify=verify,
            allow_redirects=False,
            stream=True,
            timeout=10,
            **kwargs,
        ) as response:
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError("OIDC endpoint did not return HTTP 200")
            body = response.raw.read(1024 * 1024 + 1, decode_content=True)
            if len(body) > 1024 * 1024:
                raise ValueError("OIDC response is too large")
    result = json.loads(body)
    if not isinstance(result, dict):
        raise ValueError("Invalid OIDC response")
    return result


def discover_org_oidc(issuer):
    parsed = _https_url(issuer)
    if parsed.query:
        raise ValueError("The issuer URL cannot contain a query string")
    document = oidc_json("GET", f"{issuer.rstrip('/')}/.well-known/openid-configuration")
    if document.get("issuer") != issuer:
        raise ValueError("The issuer URL must exactly match the provider's discovery document")
    for field in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        _https_url(document.get(field))
    return document


def org_oidc_login(request, app, discovery, token_data):
    id_token = token_data.get("id_token")
    nonce = request.session.get("sso_nonce")
    if not isinstance(id_token, str) or not nonce:
        raise ValueError("Missing OIDC ID token or nonce")

    header = jwt.get_unverified_header(id_token)
    if header.get("alg") != "RS256" or not header.get("kid"):
        raise ValueError("The organisation provider must sign ID tokens with RS256")

    keys = oidc_json("GET", discovery["jwks_uri"])["keys"]
    key = next(
        (key for key in keys if key.get("kid") == header["kid"] and key.get("kty") == "RSA"),
        None,
    )
    if key is None:
        raise ValueError("The organisation provider's signing key was not found")

    claims = jwt.decode(
        id_token,
        key=jwt.PyJWK.from_dict(key, algorithm="RS256").key,
        algorithms=["RS256"],
        issuer=discovery["issuer"],
        audience=app.client_id,
        options={"require": ["exp", "iat", "sub", "nonce", "email"]},
    )
    if isinstance(claims["aud"], list) and len(claims["aud"]) > 1:
        if claims.get("azp") != app.client_id:
            raise ValueError("The ID token was issued to a different client")
    if claims["nonce"] != nonce:
        raise ValueError("The ID token nonce does not match the sign-in request")
    if not isinstance(claims["email"], str) or not claims["email"].strip():
        raise ValueError("The ID token does not contain an email address")
    if claims.get("email_verified") is not True:
        raise ValueError("The identity provider must verify the user's email address")

    provider = OrganisationOpenIDConnectProvider(request, app=app)
    return provider.sociallogin_from_response(request, claims)
