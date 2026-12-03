from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("api", "0141_gcp_secret_manager_sync_choices")]

    operations = [
        migrations.AlterField(
            model_name="organisationssoprovider",
            name="provider_type",
            field=models.CharField(
                max_length=50,
                choices=[
                    ("entra_id", "Microsoft Entra ID"),
                    ("okta", "Okta"),
                    ("authentik", "Authentik"),
                    ("keycloak", "Keycloak"),
                ],
            ),
        ),
        migrations.AddConstraint(
            model_name="organisationssoprovider",
            constraint=models.UniqueConstraint(
                fields=["organisation"],
                condition=models.Q(enabled=True, provider_type__in=("authentik", "keycloak")),
                name="one_enabled_builtin_sso_provider_per_org",
            ),
        ),
    ]
