from django.conf import settings
from django.utils import timezone

from api.models import (
    Organisation,
    OrganisationMember,
    OrganisationSSOProvider,
)
from api.utils.access.permissions import user_has_permission
from api.utils.network import validate_url_is_safe
from api.utils.sso import (
    SUPPORTED_ORG_SSO_TYPES,
    get_org_provider_meta,
    resolve_issuer,
    validate_provider_config,
)
from django.core.exceptions import ValidationError
from django.db import transaction
import graphene
import logging
from graphql import GraphQLError

from backend.edition import Feature, feature_enabled, unavailable_message

logger = logging.getLogger(__name__)

CLOUD_HOSTED = settings.APP_HOST == "cloud"


def _check_sso_entitlement(org):
    """Require the edition to support organisation SSO."""
    if not feature_enabled(Feature.ENTERPRISE_SSO):
        raise GraphQLError(unavailable_message(Feature.ENTERPRISE_SSO))


def _check_oidc_discovery(provider_type, config):
    """Fetch the discovery document and run the OIDC issuer-match check —
    catches misconfigurations (e.g. an Okta '-admin' console URL) at save
    time instead of failing every login at token validation. Raises
    ValueError with an admin-facing message; upstream response bodies are
    never surfaced."""
    from api.views.sso import _safe_oidc_request

    issuer = resolve_issuer(provider_type, config)
    if not issuer:
        raise ValueError("Unsupported provider type")

    meta = get_org_provider_meta(provider_type)
    if meta.get("org_oidc"):
        from api.utils.org_oidc import discover_org_oidc

        try:
            discover_org_oidc(issuer)
        except Exception as e:
            logger.warning("Organisation OIDC discovery failed: %s", type(e).__name__)
            raise ValueError(
                "Could not validate OIDC discovery. Use the exact issuer URL "
                "reported by the provider and ensure its HTTPS endpoint is reachable."
            ) from e
        return

    if CLOUD_HOSTED:
        try:
            validate_url_is_safe(issuer)
        except ValidationError:
            raise ValueError("Issuer URL is not a valid public HTTPS endpoint")

    discovery_url = f"{issuer.rstrip('/')}/.well-known/openid-configuration"
    try:
        resp = _safe_oidc_request("GET", discovery_url, timeout=10)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logger.warning(f"OIDC discovery failed while validating config for {issuer}: {e}")
        raise ValueError(
            "Could not fetch the OIDC discovery document from this issuer. "
            "Check the issuer URL and that it is reachable from the server."
        )

    if "authorization_endpoint" not in data or "token_endpoint" not in data:
        raise ValueError("OIDC discovery document is missing required endpoints")

    doc_issuer = " ".join(str(data.get("issuer", ""))[:200].split())
    if doc_issuer.rstrip("/") != issuer.rstrip("/"):
        raise ValueError(
            f"The provider reports its issuer as '{doc_issuer}' — update the "
            "configuration to use that exact value. Tokens are validated "
            "against the reported issuer, so a mismatch fails every sign-in."
        )


class CreateOrganisationSSOProviderMutation(graphene.Mutation):
    # SSO config mutations bypass OrgSSOEnforcementMiddleware so a
    # locked-out admin can recover from require_sso=True with no
    # working provider. Owner/Admin role gating in mutate() is the
    # only safety net here — keep it.
    bypass_sso_enforcement = True

    class Arguments:
        org_id = graphene.ID(required=True)
        provider_type = graphene.String(required=True)
        name = graphene.String(required=True)
        config = graphene.JSONString(required=True)

    provider_id = graphene.ID()

    @classmethod
    def mutate(cls, root, info, org_id, provider_type, name, config):
        user = info.context.user
        org = Organisation.objects.get(id=org_id)

        if not user_has_permission(user, "create", "SSO", org):
            raise GraphQLError(
                "You don't have the permissions required to configure SSO in this organisation"
            )

        _check_sso_entitlement(org)

        meta = get_org_provider_meta(provider_type)
        if not meta:
            raise GraphQLError(f"Unsupported provider type: {provider_type}")

        if OrganisationSSOProvider.objects.filter(
            organisation=org, provider_type=provider_type
        ).exists():
            raise GraphQLError(
                f"An SSO provider of type '{meta['label']}' is already configured for this organisation"
            )

        try:
            validate_provider_config(provider_type, config, require_secret=True)
            _check_oidc_discovery(provider_type, config)
        except ValueError as e:
            raise GraphQLError(str(e))

        member = OrganisationMember.objects.get(
            user=user, organisation=org, deleted_at=None
        )

        provider = OrganisationSSOProvider.objects.create(
            organisation=org,
            provider_type=provider_type,
            name=name,
            config=config,
            enabled=False,
            created_by=member,
            updated_by=member,
        )

        return CreateOrganisationSSOProviderMutation(provider_id=provider.id)


class UpdateOrganisationSSOProviderMutation(graphene.Mutation):
    # See CreateOrganisationSSOProviderMutation — admins must be able
    # to deactivate the only enabled provider to recover from a
    # require_sso=True lockout. The auto-flip at lines ~150-170 below
    # depends on this mutation actually reaching its mutate().
    bypass_sso_enforcement = True

    class Arguments:
        provider_id = graphene.ID(required=True)
        name = graphene.String()
        config = graphene.JSONString()
        enabled = graphene.Boolean()

    ok = graphene.Boolean()

    @classmethod
    def mutate(cls, root, info, provider_id, name=None, config=None, enabled=None):
        user = info.context.user
        provider = OrganisationSSOProvider.objects.get(id=provider_id)

        if not user_has_permission(user, "update", "SSO", provider.organisation):
            raise GraphQLError(
                "You don't have the permissions required to update SSO in this organisation"
            )

        _check_sso_entitlement(provider.organisation)

        if provider.provider_type in SUPPORTED_ORG_SSO_TYPES:
            with transaction.atomic():
                # Serialize provider changes for this organisation. Deactivating
                # the previous provider and saving its replacement are one write.
                Organisation.objects.select_for_update().get(id=provider.organisation_id)
                provider = OrganisationSSOProvider.objects.get(id=provider_id)
                return cls._update(user, provider, name, config, enabled)

        if not get_org_provider_meta(provider.provider_type):
            raise GraphQLError("Unsupported provider type")
        return cls._update(user, provider, name, config, enabled)

    @classmethod
    def _update(cls, user, provider, name, config, enabled):
        provider_id = provider.id
        member = OrganisationMember.objects.get(
            user=user, organisation=provider.organisation, deleted_at=None
        )

        if name is not None:
            provider.name = name

        if (
            provider.provider_type in SUPPORTED_ORG_SSO_TYPES
            and provider.organisation.require_sso
            and (
                (enabled and not provider.enabled)
                or (provider.enabled and config is not None)
            )
        ):
            raise GraphQLError("Disable SSO enforcement before changing the active provider.")

        if config is not None:
            existing_config = provider.config.copy()
            secret_was_provided = False
            for key, value in config.items():
                if key == "client_secret" and not value:
                    continue
                if key == "client_secret":
                    secret_was_provided = True
                existing_config[key] = value
            try:
                validate_provider_config(
                    provider.provider_type,
                    existing_config,
                    require_secret=secret_was_provided,
                )
                _check_oidc_discovery(provider.provider_type, existing_config)
            except ValueError as e:
                raise GraphQLError(str(e))
            provider.config = existing_config

        if enabled is not None:
            if enabled:
                # Enabling this provider — deactivate all others in the org
                OrganisationSSOProvider.objects.filter(
                    organisation=provider.organisation, enabled=True
                ).exclude(id=provider_id).update(enabled=False)
            elif provider.enabled and provider.organisation.require_sso:
                # Deactivating the currently-active provider while SSO is
                # enforced would lock everyone (including this admin) out
                # on their next request, since no provider would be able
                # to authenticate them. Mirror the delete-mutation policy:
                # turn enforcement off when the last active provider goes
                # inactive. The admin can re-enforce after (re-)activating.
                still_has_active = (
                    OrganisationSSOProvider.objects.filter(
                        organisation=provider.organisation, enabled=True
                    )
                    .exclude(id=provider_id)
                    .exists()
                )
                if not still_has_active:
                    provider.organisation.require_sso = False
                    provider.organisation.save()
                    from backend.graphene.middleware import (
                        OrgSSOEnforcementMiddleware,
                    )
                    OrgSSOEnforcementMiddleware.invalidate_decision(
                        provider.organisation_id
                    )
            provider.enabled = enabled

        provider.updated_by = member
        provider.save()

        return UpdateOrganisationSSOProviderMutation(ok=True)


class DeleteOrganisationSSOProviderMutation(graphene.Mutation):
    # See CreateOrganisationSSOProviderMutation.
    bypass_sso_enforcement = True

    class Arguments:
        provider_id = graphene.ID(required=True)

    ok = graphene.Boolean()

    @classmethod
    def mutate(cls, root, info, provider_id):
        user = info.context.user
        provider = OrganisationSSOProvider.objects.get(id=provider_id)

        if not user_has_permission(user, "delete", "SSO", provider.organisation):
            raise GraphQLError(
                "You don't have the permissions required to delete SSO in this organisation"
            )

        # If this was the active provider and SSO was enforced, turn off enforcement
        if provider.enabled and provider.organisation.require_sso:
            provider.organisation.require_sso = False
            provider.organisation.save()
            from backend.graphene.middleware import OrgSSOEnforcementMiddleware
            OrgSSOEnforcementMiddleware.invalidate_decision(
                provider.organisation_id
            )

        provider.delete()

        return DeleteOrganisationSSOProviderMutation(ok=True)


class TestOrganisationSSOProviderMutation(graphene.Mutation):
    # See CreateOrganisationSSOProviderMutation. Admins need to be
    # able to test a replacement provider before re-enabling
    # require_sso, even from a password session.
    bypass_sso_enforcement = True

    class Arguments:
        provider_id = graphene.ID(required=True)

    success = graphene.Boolean()
    error = graphene.String()

    @classmethod
    def mutate(cls, root, info, provider_id):
        user = info.context.user
        provider = OrganisationSSOProvider.objects.get(id=provider_id)

        if not user_has_permission(user, "update", "SSO", provider.organisation):
            raise GraphQLError(
                "You don't have the permissions required to test SSO in this organisation"
            )

        try:
            _check_oidc_discovery(provider.provider_type, provider.config)
        except ValueError as e:
            return TestOrganisationSSOProviderMutation(success=False, error=str(e))

        return TestOrganisationSSOProviderMutation(success=True, error=None)


class UpdateOrganisationSecurityMutation(graphene.Mutation):
    # The toggle that flips require_sso. Must be reachable from a
    # password session so an admin who's locked themselves out can
    # disable enforcement.
    bypass_sso_enforcement = True

    class Arguments:
        org_id = graphene.ID(required=True)
        require_sso = graphene.Boolean(required=True)

    ok = graphene.Boolean()
    session_invalidated = graphene.Boolean()

    @classmethod
    def mutate(cls, root, info, org_id, require_sso):
        user = info.context.user
        org = Organisation.objects.get(id=org_id)

        if not user_has_permission(user, "update", "SSO", org):
            raise GraphQLError(
                "You don't have the permissions required to update SSO settings"
            )

        if require_sso:
            active = OrganisationSSOProvider.objects.filter(
                organisation=org,
                enabled=True,
                provider_type__in=SUPPORTED_ORG_SSO_TYPES,
            ).first()
            if not active:
                raise GraphQLError("Cannot enforce SSO without an active SSO provider")
            session = info.context.session
            if (
                session.get("auth_method") != "sso"
                or session.get("auth_sso_provider_id") != str(active.id)
                or session.get("auth_sso_org_id") != str(org.id)
            ):
                raise GraphQLError("Sign in with the active organisation provider before enforcing SSO.")

        org.require_sso = require_sso
        org.save()

        from backend.graphene.middleware import OrgSSOEnforcementMiddleware
        OrgSSOEnforcementMiddleware.invalidate_decision(org.id)

        return UpdateOrganisationSecurityMutation(ok=True, session_invalidated=False)
