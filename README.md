# LibreSeal

Free, self-hosted secrets management for homelabs and small teams — web UI, REST/GraphQL API, a CLI and agent skills, with end-to-end encryption.

[Project homepage](https://dos2locos.github.io/libreseal/) · [Latest release](https://github.com/Dos2Locos/libreseal/releases/latest)
> **LibreSeal is an independent community fork of [Phase Console](https://github.com/phasehq/console).** It is not affiliated with, sponsored by or endorsed by Phase or Phi Security Inc. See [Relationship with Phase](#relationship-with-phase).

## Status

**v0.1.0 — early, homelab-ready.** The core (apps, environments, secrets, service accounts, RBAC, audit logs, syncs, recovery) is inherited from Phase Console v2.77.2 and verified end to end with Docker Compose, the `libreseal` CLI and the agent skills (see [Verified combination](#verified-combination)). Releases publish signed multi-arch images (`linux/amd64`, `linux/arm64`) to `ghcr.io/dos2locos` and signed CLI binaries; building everything from source remains supported.

| Area | State |
|------|-------|
| Web UI, secrets CRUD, apps, environments (incl. custom), folders, references, history | ✅ |
| Service accounts, custom roles, teams, least-privilege access, audit logs | ✅ (no plan restrictions) |
| REST API (`/service/public/v1/`) and GraphQL | ✅ (unchanged contracts) |
| End-to-end encryption, account recovery phrase, optional server-side encryption (SSE) | ✅ |
| Third-party syncs (GitHub, GitLab, AWS, GCP, Azure, Vault, Cloudflare, …) | Inherited, not re-verified |
| Sign-in: email/password, Google, GitHub, GitLab, Authentik, Keycloak, Authelia | See [Configuration](#configuration) |
| Organisation OIDC SSO with Authentik and Keycloak | Available in Access → SSO → OIDC Providers |
| Dynamic secrets, secret rotation, log streams, SCIM, legacy Enterprise SSO adapters | ❌ Not available (see [Limitations](#compatibility-and-limitations)) |
| Network access policies (IP/CIDR allow-lists) | ✅ Clean-room implementation, enforced on UI, GraphQL and REST |
| Kubernetes / Helm | ❌ Not adapted yet |

## Quick start (server)

Requirements: Docker with Compose v2.17+ and openssl. Nothing is compiled: `docker compose up -d` pulls the published images `ghcr.io/dos2locos/libreseal-{backend,frontend,nginx}` pinned to the version of the files you run.

From a release's deployment bundle (no clone needed; replace `X.Y.Z` with a version from [Releases](https://github.com/Dos2Locos/libreseal/releases)):

```sh
curl -fLO https://github.com/Dos2Locos/libreseal/releases/download/vX.Y.Z/libreseal-deploy-X.Y.Z.tar.gz
curl -fLO https://github.com/Dos2Locos/libreseal/releases/download/vX.Y.Z/checksums.txt
sha256sum -c checksums.txt
tar -xzf libreseal-deploy-X.Y.Z.tar.gz && cd libreseal-deploy-X.Y.Z
./scripts/libreseal-init.sh                       # writes .env (mode 600) with random secrets
# or: ./scripts/libreseal-init.sh --host secrets.lan --https-port 8443 --http-port 8080
docker compose up -d
```

Or from a clone, checked out at a release tag:

```sh
git clone --branch vX.Y.Z https://github.com/Dos2Locos/libreseal.git
cd libreseal
./scripts/libreseal-init.sh
docker compose up -d
```

Deploy from a bundle or a tag, not from `main`: right after a version bump, `main` can point at images that are not published yet.

**Build from source instead** (needs git and ~4 GB RAM for the frontend build; local images are tagged `libreseal/*:local`):

```sh
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

**Verify the images** (needs [cosign](https://docs.sigstore.dev/cosign/system_config/installation/)); each image is signed by the release workflow of this repository, without long-lived keys, and carries an SBOM and build provenance:

```sh
for img in backend frontend nginx; do
  cosign verify "ghcr.io/dos2locos/libreseal-$img:X.Y.Z" \
    --certificate-identity-regexp '^https://github.com/Dos2Locos/libreseal/.github/workflows/release.yml@refs/tags/v' \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com
done
docker buildx imagetools inspect ghcr.io/dos2locos/libreseal-backend:X.Y.Z --format '{{ json .SBOM }}'
```

Open `https://<host>[:port]`, create the first account (no SMTP is needed — email verification is skipped when SMTP is not configured), create your organisation and **store the recovery kit offline**.

The bundled nginx uses a self-signed certificate. For LAN use, accept it or mount your own certificate; for public domains see the `docker-compose` skill for Let's Encrypt.

Check health:

```sh
docker compose ps
curl -ks https://localhost/service/health/        # {"status": "alive", "version": "v0.1.0"}
```

Upgrade: back up, switch to the new version's files (new bundle, or `git fetch --tags && git checkout vX.Y.Z`), then `docker compose pull && docker compose up -d` (migrations run automatically). To pin a version without changing files, set `LIBRESEAL_VERSION=X.Y.Z` in `.env`.

**Migrating an instance built from source** (installed before images were published, with `docker compose up -d --build`): keep your `.env` and data volume, then

```sh
./scripts/libreseal-backup.sh
git pull                                           # or check out the release tag
docker compose pull && docker compose up -d        # same container names, volume and .env
docker image rm libreseal/backend:local libreseal/frontend:local libreseal/nginx:local   # optional cleanup
```

To keep building from source instead, add `-f docker-compose.yml -f docker-compose.build.yml` to your `docker compose` commands.

### Configuration

All settings live in `.env` (template: [`.env.example`](.env.example)). Key variables: `HOST`, `PUBLIC_URL`, `HTTP_PORT`, `HTTPS_PORT`, `ENABLE_PASSWORD_AUTH`, `NGINX_REAL_IP_FROM` (see [Network access policies](#network-access-policies)), `SSO_PROVIDERS` (`google`, `github`, `gitlab`, `authentik`, `keycloak`, `authelia`) and their credentials, optional `SMTP_*`. Never commit `.env`.

Set `REQUIRE_PASSWORD_SIGNUP_INVITE=true` to require a valid, unexpired organisation invitation addressed to the registration email. Enable it after creating your first account and organisation. It applies to new password accounts and leaves password login, password recovery and SSO flows unchanged.

#### Organisation sign-in with Authentik or Keycloak

In **Access → SSO → OIDC Providers**, select Authentik or Keycloak. Create a confidential client in your identity provider, enable the authorization code flow with PKCE (S256), and copy the exact redirect URI shown by LibreSeal. Enter the issuer from the discovery document, client ID and client secret, then save and activate the provider. Configure RS256 ID tokens with the `openid`, `email` and `profile` scopes and a verified email claim.

Existing members first link the provider in **Account → Sign-in methods**. Use **Test SSO** or sign in with the linked provider before enabling enforcement. The organisation configuration takes effect without restarting the server. Organisation and instance providers use separate callback URIs.

OIDC endpoints must use HTTPS. For an identity provider on a private network, the instance operator can set `ORG_SSO_TRUSTED_HOSTS` to the exact DNS hostnames used by its discovery, token and signing-key endpoints. Restart the backend after changing this trust setting. TLS certificate verification remains enabled.

#### Instance sign-in with Authentik or Keycloak

Create a confidential OpenID Connect client with the authorization code flow and scopes `openid`, `email`, and `profile`. Register the exact redirect URI below, substituting your LibreSeal `PUBLIC_URL` for `https://secrets.example.com`.

| Provider | Redirect URI | Variables in `.env` |
| --- | --- | --- |
| Authentik | `https://secrets.example.com/api/auth/callback/authentik` | `AUTHENTIK_URL` (server base URL), `AUTHENTIK_APP_SLUG` (application slug), `AUTHENTIK_CLIENT_ID`, `AUTHENTIK_CLIENT_SECRET` |
| Keycloak | `https://secrets.example.com/api/auth/callback/keycloak` | `KEYCLOAK_ISSUER` (public realm URL, e.g. `https://sso.example.com/realms/my-realm`), `KEYCLOAK_CLIENT_ID`, `KEYCLOAK_CLIENT_SECRET` |

In Authentik, attach the provider to the application and select a signing key so it issues RS256 ID tokens. In Keycloak, enable **Client authentication** and **Standard flow**, use **Client ID and Secret** authentication, and use RS256 ID tokens. The realm must include the user's email and `email_verified: true` in the ID token. Enable email verification in the realm or verify the user's address through your identity administration process. Use a single stable realm for Keycloak identities linked to LibreSeal.

Set `SSO_PROVIDERS=authentik`, `SSO_PROVIDERS=keycloak`, or `SSO_PROVIDERS=authentik,keycloak`. Use a LibreSeal build that includes your provider and rerun `docker compose up -d` so the frontend and backend pick up the configuration. The backend needs HTTPS access to the provider's discovery, token, and signing-key endpoints. Keep `ENABLE_PASSWORD_AUTH=true` while testing a complete sign-in in a separate session.


## CLI

The CLI lives in [Dos2Locos/libreseal-cli](https://github.com/Dos2Locos/libreseal-cli) (GPL-3.0):

Install a signed binary from its [Releases](https://github.com/Dos2Locos/libreseal-cli/releases) (verification steps in its README) or build it from source:

```sh
git clone https://github.com/Dos2Locos/libreseal-cli.git
cd libreseal-cli && ./scripts/install-from-source.sh     # needs Go 1.25+

libreseal auth                                 # asks for your server URL; webauth or --mode token
libreseal apps list
libreseal init --app-id <APP_ID> --env development
libreseal secrets create DB_PASSWORD --random base64url --length 48 --type sealed
libreseal secrets import .env && libreseal secrets export --format json
libreseal run 'npm start'                      # inject secrets into a process
```

`libreseal` has no default host and accepts `LIBRESEAL_HOST` / `LIBRESEAL_SERVICE_TOKEN` (and the `PHASE_*` names as aliases). For a self-signed test instance only: `LIBRESEAL_VERIFY_SSL=False`. `libreseal update` prints update instructions; nothing is downloaded from third parties.

## Agent skills

[Dos2Locos/libreseal-skills](https://github.com/Dos2Locos/libreseal-skills) (MIT):

```sh
npx skills add Dos2Locos/libreseal-skills -s docker-compose     # deploy/backup/upgrade LibreSeal
npx skills add Dos2Locos/libreseal-skills -s libreseal-usage    # use LibreSeal safely from an agent
```

The version-matched CLI guide is embedded in the CLI: a human runs `libreseal ai enable` to install it for Claude Code, Cursor, Copilot, Codex or OpenCode. When an agent is detected the CLI blocks `printenv`/`env`/`export`/`set` inside `libreseal run`, disables `libreseal shell` and redacts sealed values — defence in depth only.

## Permissions for applications and agents

1. Create a **service account** (Access → Service Accounts). Keep the default `Service` role or create a **custom role** (Access → Roles), e.g. read-only (`Secrets: read`, `Environments: read`).
2. Grant it access only to the app and environments it needs (App → Access → Add, or *Add App* on the account).
3. Generate a token (expiry recommended) and hand it to the workload through its environment, never through files in version control:
   ```sh
   export LIBRESEAL_HOST=https://secrets.lan LIBRESEAL_SERVICE_TOKEN='pss_service:v2:…'
   libreseal run './start.sh'
   ```
4. Agents must get their **own** least-privilege service account token — never a personal or admin token.

REST access to decrypted values (`GET /service/public/v1/secrets/?app_id=…&env=…` with `Authorization: Bearer ServiceAccount <token>`) requires enabling **server-side encryption (SSE)** for that app (App → Settings). SSE lets the server read the app's secrets; the CLI and UI work without it (end-to-end encrypted). Out-of-scope requests are denied (401/403).

## Network access policies

Access Control → Network lets you define allow-lists of IP addresses and CIDR ranges (IPv4 and IPv6) and assign them to members or service accounts, or make them global for the organisation. When any policy applies to an account, requests from that account are accepted only from a client IP covered by at least one applicable policy; accounts without policies are governed by RBAC alone. Invalid entries are rejected when saving and never grant access. Policies apply to the web UI, GraphQL, the REST API and service-account token issuance through AWS IAM / Azure Entra identities.

LibreSeal's verifier is a clean-room implementation (`backend/api/utils/access/network_policies.py`), written without consulting upstream Enterprise-licensed code.

**Client IP and proxies.** The backend takes the client IP from `X-Real-IP` / `X-Forwarded-For` only when the request comes from a trusted proxy (`TRUSTED_PROXY_CIDRS`; default loopback and private ranges, where the bundled nginx runs); otherwise it uses the connection address. `X-Forwarded-For` is read right to left, skipping trusted proxies, so entries supplied by the client are ignored. The bundled nginx overwrites both headers with the address it sees, so clients cannot spoof their IP.

If another reverse proxy sits in front of nginx (Traefik, Caddy, Cloudflare Tunnel…), tell nginx to trust it, or every request will appear to come from that proxy:

```sh
# .env
NGINX_REAL_IP_FROM=172.18.0.10            # IPs/CIDRs of your proxies, comma-separated
NGINX_REAL_IP_HEADER=X-Forwarded-For      # Cloudflare: CF-Connecting-IP (and list Cloudflare's ranges)
```

nginx then uses its [realip module](https://nginx.org/en/docs/http/ngx_http_realip_module.html) (recursive, so a client-supplied leftmost `X-Forwarded-For` entry is ignored). Invalid values, and ranges that would trust every client (`0.0.0.0/0`, `::/0`), stop nginx from starting. Only list proxies you control.

**Outside the bundled Compose setup** (Kubernetes, a shared VPC, a backend port reachable from other hosts) the default `TRUSTED_PROXY_CIDRS` is too broad: any host on a private network that can reach the backend could claim another client's IP. Set it to the address(es) of the proxy in front of the backend, e.g. `TRUSTED_PROXY_CIDRS=10.42.0.15/32`. Entries that trust every address (`/0`) are ignored. Never publish the backend port directly.

**Locked out?** List and delete policies from the host:

```sh
docker compose exec backend python manage.py libreseal_clear_network_policies          # list
docker compose exec backend python manage.py libreseal_clear_network_policies --yes    # delete all
docker compose exec backend python manage.py libreseal_clear_network_policies --organisation <ID or name> --yes
```

Deletions are recorded in each organisation's audit log as *Server administrator (manage.py …)*.

## Backup and restore

```sh
./scripts/libreseal-backup.sh                 # ./backups/libreseal-<UTC timestamp>.dump (mode 600)
./scripts/libreseal-restore.sh --yes <file>   # replaces ALL data in the running instance
```

A restore needs the dump **and the same `.env`** (`SERVER_SECRET`, `SECRET_KEY`, …). Users still need their password or recovery phrase to decrypt end-to-end encrypted secrets. Keep dumps and `.env` encrypted and in separate places.

## Compatibility and limitations

- **API, token formats and cryptography are unchanged** from Phase Console v2.77.2; existing Phase SDKs and the Phase CLI should keep working (only the `libreseal` CLI is verified).
- **Removed proprietary code.** Upstream ships some features only under the *Phase Console Enterprise License* (`ee/` directories): dynamic secrets, secret rotation, log streams, SCIM, the legacy Enterprise SSO adapters, license activation and billing. LibreSeal does not contain that code; the UI shows these features as *not available* and their APIs return 404 or an explicit error. Re-implementations will only be accepted as clean-room work (written without consulting `ee/` sources), each in its own OpenSpec change.
- **Migrating from Phase**: restore a Phase `pg_dump` with `libreseal-restore.sh` using the original `SECRET_KEY`/`SERVER_SECRET`. Remove dynamic and rotating secrets in Phase first (revoking their credentials): LibreSeal cannot serve them nor revoke their credentials. Clients that request dynamic secrets get an explicit error in environments that still hold them, and deleting an app, environment or folder that holds live credentials is refused. `docker compose exec backend python manage.py libreseal_remove_legacy_credentials` lists them and, once the credentials are revoked at the provider, removes them (`--yes --credentials-revoked`).
- **No plans or quotas.** The `plan` fields remain in the database/GraphQL schema for compatibility only.
- **No telemetry.** The UI only talks to your server (verified by capturing browser and container traffic with password sign-in); Next.js telemetry is disabled. Exception: users who sign in with Google, GitHub or GitLab have their profile picture loaded from that provider (`lh3.googleusercontent.com`, `avatars.githubusercontent.com`, `gitlab.com`, the only external image origins allowed by the CSP). Third-party syncs and OAuth providers you configure obviously contact their services.
- **Git history** inherited from upstream still contains the `ee/` directories in old commits. Those revisions remain under the Enterprise License and must not be used in production without a Phase subscription.
- Only the Docker Compose deployment is supported; `dev-`, `staging-` and `tailscale-` compose files are upstream leftovers.

### Verified combination

| Component | Version / commit | Verification |
|-----------|------------------|--------------|
| libreseal (server) | `7261b032` (v0.1.0, based on Phase Console v2.77.2) | Clean install, UI CRUD, API + service accounts, RBAC denials, no quotas, persistence, backup/restore, recovery phrase, outbound traffic capture |
| libreseal-cli | `132264f` (golang-sdk v2.4.1) | `scripts/e2e/cli-e2e.sh`: 29/29 |
| libreseal-skills | `b88d772` | `docker-compose` commands, `libreseal-usage/examples/agent-demo.sh` in agent mode |

Details: [`validation.md`](openspec/changes/archive/2026-10-05-establish-libreseal/validation.md) of the archived `establish-libreseal` change.

## Relationship with Phase

LibreSeal started from Phase Console v2.77.2 (MIT, © Phi Security Inc.). We keep the upstream history, copyright notices and [LICENSE](LICENSE); see [NOTICE](NOTICE) for per-component licensing. The LibreSeal name, logo and fork-specific changes are ours; Phase's trademarks belong to their owners. Thanks to the Phase team for building and open-sourcing the platform.

## Contributing (OpenSpec)

LibreSeal uses [OpenSpec](https://github.com/Fission-AI/OpenSpec) for spec-driven changes:

1. Read the project context in [`openspec/config.yaml`](openspec/config.yaml) and current specs in `openspec/specs/`.
2. Propose a bounded change: `openspec new change <name>` (or `/opsx:propose` in a supported agent), then write `proposal.md`, delta specs, `design.md` and `tasks.md`; check with `openspec validate <name> --strict`.
3. Implement task by task (`/opsx:apply`), with tests and executed validation for each task.
4. Open a PR referencing the change; it is archived (`openspec archive <name>`) once its acceptance criteria are verified.

Ground rules: no code derived from `ee/`; never fake plans or licenses; never weaken security controls (fail closed instead); keep API, token and crypto formats compatible unless a change includes a migration plan. Run `scripts/check-libreseal-guard.sh`, backend `pytest` and frontend `yarn test` before opening a PR.

Internal routing uses the network aliases `libreseal-backend` and `libreseal-frontend` (never the generic `backend`/`frontend`, which can resolve to other projects' containers when nginx is attached to a shared network such as a PaaS proxy network; `guard` enforces it). With a stack running, `scripts/tests/test-shared-network.sh https://localhost[:port]` attaches nginx (and the frontend with `ATTACH_FRONTEND=1`) to a throwaway network with impostor `backend`/`frontend` services and checks that no request reaches them.

**CI and protected `main`.** `main` in all three repositories only accepts pull requests whose required checks passed and are up to date with `main` (also enforced for admins; no direct pushes, force-pushes or deletion; no approval required while there is a single maintainer):

| Repository | Workflow | Required checks |
|------------|----------|-----------------|
| `libreseal` | `LibreSeal CI` | `guard` (no `ee/`, no billing/telemetry deps, deployment script tests), `backend`, `frontend`, `compose-build` |
| `libreseal-cli` | `Test & Build` | `test / Go Test & Vet (ubuntu-latest\|macos-latest\|windows-latest)`, `install-from-source` |
| `libreseal-skills` | `Skills CI` | `validate` |

`LibreSeal CI` never publishes anything; releases are published only by the `LibreSeal Release` workflow (see [Releases](#releases)). Maintainers can rerun it with `gh workflow run "LibreSeal CI" --ref <branch>`. The protection is versioned in [`scripts/github/protect-main.sh`](scripts/github/protect-main.sh): run it without arguments to compare GitHub with the documented rules, `--apply` to (re)apply them, and `--disable` only in an emergency (it needs an admin `gh` login).

### Releases

Versions are `vX.Y.Z` (`vX.Y.Z-rc.N` for release candidates), starting at `v0.1.0`; the tags inherited from Phase were removed from the LibreSeal forks. Only admins can create, move or delete `v*` tags (ruleset `release-tags`, managed by `scripts/github/protect-main.sh`). To release the server:

1. Open a PR that runs `scripts/set-version.sh X.Y.Z` (updates `backend/version.txt`, `frontend/package.json` and the image tag in `docker-compose.yml`; `guard` fails if they disagree) and merge it.
2. Tag the merged commit right away: `git tag vX.Y.Z origin/main && git push origin vX.Y.Z`.
3. `LibreSeal Release` checks the tag (format, on `main`, matches `backend/version.txt`), runs the full CI, builds and pushes `ghcr.io/dos2locos/libreseal-{backend,frontend,nginx}:X.Y.Z` (and `latest` unless it is an `-rc`) for amd64 and arm64, signs them with cosign and opens a **draft** release with `libreseal-deploy-X.Y.Z.tar.gz` and `checksums.txt`.
4. Review the draft and publish it.

New GHCR packages start private: after a package's first push an admin must set it to public (package settings on GitHub; the API cannot change it). The CLI is released the same way from `libreseal-cli` by pushing a `vX.Y.Z` tag on `main`.

To keep local clones free of the old upstream tags: `git fetch --prune --prune-tags origin` and, if you added Phase as a remote, `git config remote.upstream.tagOpt --no-tags`.

## License

MIT for this repository (see [LICENSE](LICENSE) and [NOTICE](NOTICE)). The CLI is GPL-3.0; the skills are MIT.
