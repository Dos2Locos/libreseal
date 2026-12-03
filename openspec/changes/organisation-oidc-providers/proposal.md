## Motivo

Las organizaciones de LibreSeal necesitan configurar Authentik o Keycloak desde la consola, incluida la activación del proveedor y su primer inicio de sesión.

## Alcance

- Solo cambia el repositorio `libreseal`.
- Implementación propia sobre los flujos OIDC y GraphQL del núcleo MIT.
- Los adaptadores de `ee/` para Entra ID y Okta quedan fuera del cambio. También quedan fuera SCIM, SAML y la gestión de proveedores desde CLI o skills.
