## ADDED Requirements

### Requirement: SSO OIDC de organización
LibreSeal SHALL permitir a los administradores autorizados configurar Authentik y Keycloak desde Access → SSO → OIDC Providers.

#### Scenario: Configurar un proveedor
- **WHEN** un administrador guarda el emisor HTTPS, ID y secreto cliente de Authentik o Keycloak
- **THEN** el proveedor aparece en la organización sin exponer el secreto en la consulta GraphQL
- **AND** un miembro puede vincular su identidad y autenticarse una vez activado el proveedor

#### Scenario: Imponer SSO
- **WHEN** un administrador intenta imponer SSO sin una sesión iniciada mediante el proveedor activo de la organización
- **THEN** la mutación rechaza el cambio

## MODIFIED Requirements

### Requirement: Funciones no disponibles explícitas
Las funciones que solo existen bajo licencia Enterprise, incluidos los adaptadores heredados de SSO, SHALL mostrarse como no disponibles y sus API SHALL responder con un error explícito, sin ofrecer compra ni upgrade.

#### Scenario: UI de función no disponible
- **WHEN** un usuario abre Integrations → Log streams o el menú de crear secreto dinámico o rotatorio
- **THEN** la UI indica que la función no está disponible sin enlaces de compra

#### Scenario: API de dynamic secrets
- **WHEN** un cliente llama a `GET /service/public/v1/secrets/dynamic/` con un token válido
- **THEN** recibe 404 o 501 con un mensaje que indica que la función no está disponible en LibreSeal

#### Scenario: Lectura de secretos sin dynamic secrets
- **WHEN** un cliente lee `GET /service/public/v1/secrets/?app_id=<id>&env=<env>`
- **THEN** recibe los secretos estáticos con el mismo formato que upstream
