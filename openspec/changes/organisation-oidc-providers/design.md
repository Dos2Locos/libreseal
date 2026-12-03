## Diseño

La pantalla existente gestiona dos tipos de proveedor. GraphQL conserva los permisos SSO y el cifrado del secreto cliente, que queda fuera de la configuración pública.

El flujo de código de autorización usa estado, nonce y PKCE S256. El emisor debe coincidir con el anunciado y las solicitudes HTTPS se conectan a una IP validada sin seguir redirecciones. En instalaciones propias, el operador puede confiar en nombres de host privados concretos.

Las identidades de organización se vinculan al proveedor, emisor y cliente configurados. Los miembros existentes vinculan su identidad desde una sesión autenticada. Para imponer SSO, el administrador debe iniciar sesión mediante el proveedor activo.
