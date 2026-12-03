"""Only the LibreSeal organisation OIDC providers are available."""

import pytest

from api.utils.sso import get_org_provider_meta


@pytest.mark.parametrize("provider_type", ["entra_id", "okta", "unknown"])
def test_legacy_org_provider_unavailable(provider_type):
    assert get_org_provider_meta(provider_type) is None


@pytest.mark.parametrize("provider_type", ["authentik", "keycloak"])
def test_libreseal_org_provider_available(provider_type):
    assert get_org_provider_meta(provider_type)["org_oidc"] is True


def test_instance_registry_references_no_enterprise_adapters():
    from api.views import sso

    with open(sso.__file__) as f:
        assert '"ee.' not in f.read()
