from allauth.socialaccount import providers
from allauth.socialaccount.providers.oauth2.views import OAuth2Error
from django.conf import settings

from api.authentication.adapters.generic.provider import GenericOpenIDConnectProvider
from api.authentication.adapters.generic.views import GenericOpenIDConnectAdapter


class KeycloakOpenIDConnectProvider(GenericOpenIDConnectProvider):
    id = "keycloak"
    name = "Keycloak"


class KeycloakOpenIDConnectAdapter(GenericOpenIDConnectAdapter):
    provider_id = KeycloakOpenIDConnectProvider.id

    def __init__(self, request):
        self.expected_issuer = settings.SOCIALACCOUNT_PROVIDERS["keycloak"]["APP"][
            "settings"
        ]["issuer"]
        if self.expected_issuer:
            self.oidc_config_url = (
                f"{self.expected_issuer}/.well-known/openid-configuration"
            )
        super().__init__(request)

    def _get_user_data(self, token, id_token, app, expected_nonce=None):
        claims = super()._get_user_data(token, id_token, app, expected_nonce)
        if claims.get("email_verified") is not True:
            raise OAuth2Error("Keycloak must verify the user's email address")
        return claims


providers.registry.register(KeycloakOpenIDConnectProvider)
