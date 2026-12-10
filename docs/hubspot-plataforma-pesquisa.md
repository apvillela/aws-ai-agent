# HubSpot developer platform: research notes for a multi-portal OAuth app (Dec 2026)

Scope: Python/FastAPI backend (no Node runtime code), webhooks + OAuth, many portals (mostly Starter).
Source = developers.hubspot.com, read 2026-12-10. `D` = `https://developers.hubspot.com/docs`.
Every row cites its page. **UNCONFIRMED** = not stated in official docs; inferred or missing.

## 0. Key facts

| Fact | Value | Source |
|---|---|---|
| Legacy public app creation | disabled: May 26 2026 (new accts) / Jun 23 2026 (older accts) | https://developers.hubspot.com/changelog/legacy-public-app-creation-sunset |
| Legacy private app creation | disabled: Sep 28 2026 (new) / Oct 26 2026 (older). Existing apps keep working | https://developers.hubspot.com/changelog/legacy-private-app-creation-sunset |
| Platform versions | `2026.09` Current (Sep 8 2026), `2026.03` Supported, `2025.2` Supported, `2025.1` sunset Aug 1 2026, `2023.2` sunset Oct 1 2025 | D/developer-tooling/platform/versioning |
| Support window | GA every Mar/Sep; Current 6 mo → Supported → Unsupported at 18 mo (uploads fail) | D/developer-tooling/platform/versioning |
| CLI | `@hubspot/cli`, recommended `8.19.0`; Node ≥20 for the CLI | D/developer-tooling/local-development/hubspot-cli/install-the-cli |
| `hs project create --platform-version` default | `2026.03` per the docs → pass `2026.09` explicitly | D/developer-tooling/local-development/hubspot-cli/project-commands |
| API versioning | date-based since Mar 30 2026: `/crm/objects/2026-09/...`; `v1..v4` paths "still supported at their previous URLs" | D/developer-tooling/platform/versioning |
| Multi-account install | requires `auth.type: oauth` | D/apps/developer-platform/build-apps/authentication/overview |

## 1. Projects: layout, config, CLI flow

### Layout (D/apps/developer-platform/build-apps/app-configuration)

```
sentinel-hubspot/
├── hsproject.json
└── src/
    └── app/
        ├── app-hsmeta.json            # top-level app schema (file name must end in -hsmeta.json)
        └── webhooks/
            └── webhooks-hsmeta.json   # webhook component
```
Other feature dirs (`cards/ functions/ settings/ pages/ workflow-actions/ app-events/ app-objects/ telemetry/`) not needed: a webhooks-only app has no Node code.

### `hsproject.json` (D/developer-tooling/platform/versioning)
```json
{ "name": "sentinel-hubspot", "srcDir": "src", "platformVersion": "2026.09" }
```

### `src/app/app-hsmeta.json` for Sentinel (fields from D/apps/developer-platform/build-apps/app-configuration)
```json
{
  "uid": "sentinel_lead_scoring",
  "type": "app",
  "config": {
    "name": "Sentinel Lead Scoring",
    "description": "Scores new contacts, writes sentinel_* properties and a follow-up task for the contact owner.",
    "logo": "/app/app-logo.png",
    "distribution": "marketplace",
    "auth": {
      "type": "oauth",
      "redirectUrls": [
        "https://api.example.com/hubspot/oauth/callback",
        "http://localhost:8000/hubspot/oauth/callback"
      ],
      "requiredScopes": [
        "crm.objects.contacts.read",
        "crm.objects.contacts.write",
        "crm.schemas.contacts.write"
      ],
      "optionalScopes": [],
      "conditionallyRequiredScopes": []
    },
    "support": {
      "supportEmail": "support@example.com",
      "documentationUrl": "https://example.com/docs",
      "supportUrl": "https://example.com/support"
    }
  }
}
```

| Field | Rule | Source |
|---|---|---|
| `uid` | ≤64 chars `[A-Za-z0-9_.-]`, unique in project. Changing it later = new component | D/apps/developer-platform/build-apps/app-configuration, D/apps/developer-platform/build-apps/create-an-app |
| `type` | `app` (must match folder) | app-configuration |
| `name` ≤200, `description` ≤8192 | required | app-configuration |
| `distribution` | `marketplace` (listable, OAuth) or `private` (allowlist ≤10 accts w/ OAuth, or 1 acct w/ `static`) | app-configuration; D/apps/developer-platform/build-apps/authentication/overview |
| `auth.type` | `oauth` or `static` | app-configuration |
| `auth.redirectUrls` | 1–20; HTTPS only, except `http://localhost`. Domain required (no IPs) | app-configuration; D/apps/developer-platform/build-apps/authentication/oauth/working-with-oauth |
| `auth.requiredScopes` | ≥1; all must be in install URL `scope` | app-configuration |
| `optionalScopes` / `conditionallyRequiredScopes` | OAuth only | app-configuration; D/apps/developer-platform/build-apps/authentication/scopes |
| `isUserLevel` | default `false` (account-level). 2026.09 feature | app-configuration; versioning |
| `permittedUrls` | only for UI extensions fetch/iframe/img; omit | app-configuration |
| `oauth` scope | "added by default to all apps" | D/apps/developer-platform/build-apps/authentication/scopes |

### Scopes needed (D/apps/developer-platform/build-apps/authentication/scopes)

| Need | Scope | Tier note |
|---|---|---|
| read contact + `hubspot_owner_id`, webhook `contact.creation` | `crm.objects.contacts.read` | "Available to all accounts" |
| write `sentinel_*` values | `crm.objects.contacts.write` | all accounts |
| create property group + properties | `crm.schemas.contacts.write` (GET groups also accepts it) | all accounts |
| create task + associate to contact | `crm.objects.contacts.read` + `crm.objects.contacts.write` (Tasks API "Required Scopes") | API tier FREE |
| owner details (optional) | `crm.objects.owners.read` | not needed if you only copy `hubspot_owner_id` |

Tasks: the scopes reference lists no `crm.objects.tasks.*` scope; the create-task OpenAPI spec lists `crm.objects.tasks.write` among alternatives. Request contacts read/write only (listing rule: request only used scopes). Sources: D/api-reference/latest/crm/activities/tasks/guide, D/api-reference/latest/crm/activities/tasks/create-task.

### Install limits (D/apps/developer-platform/build-apps/manage-apps-in-hubspot#installation-limits)

| Config | Max installs |
|---|---|
| `static` | 1 standard account at a time + 10 developer test accounts |
| `private` + `oauth` | 10 allowlisted accounts (test accounts excluded) |
| `marketplace` + `oauth`, not listed | **25** accounts (test accounts excluded) |
| `marketplace` + `oauth`, listed | unlimited |

Marketplace app before installing anywhere but test accounts: Distribution tab → **Begin publishing** → sign the Acceptable Use Policy. Installer must be Super Admin or have *HubSpot Marketplace access* permission. Same page.

### CLI flow (D/developer-tooling/local-development/hubspot-cli/project-commands)

| Command | Notes |
|---|---|
| `hs account auth` | personal access key (Development → Keys) |
| `hs project create [--name --dest --platform-version --project-base app --distribution marketplace --auth oauth --features webhooks]` | creates `hsproject.json` + `src/` |
| `hs project add --features webhooks` | add a feature later |
| `hs project validate` | validates `app-hsmeta.json` |
| `hs project upload [--skip-auto-deploy]` | creates build; new projects **auto-deploy by default** |
| `hs project deploy [--build <id>] [--profile]` | deploy latest successful or a given build |
| `hs project list-builds`, `hs project open`, `hs project info --json` | inspection |
| `hs app logs --type webhooks\|oauth-authorization --tail` | delivery / install logs |
| `hs project dev` | local dev server for UI extensions (port 4828). Not needed for a webhooks-only app; `.json` changes always need `upload` |
| `hs project profile add` | config profiles = variables in component config (e.g. dev vs prod `targetUrl`). See D/developer-tooling/local-development/build-with-config-profiles |

Client ID/secret: `hs project open` → Project Components → app → **Auth** tab. Secret rotation on the same tab (D/apps/developer-platform/build-apps/manage-apps-in-hubspot#rotate-client-secret).

## 2. Webhooks in projects

### `src/app/webhooks/webhooks-hsmeta.json` (D/apps/developer-platform/add-features/configure-webhooks)
```json
{
  "uid": "sentinel_webhooks",
  "type": "webhooks",
  "config": {
    "settings": { "targetUrl": "https://api.example.com/hubspot/webhook", "maxConcurrentRequests": 10 },
    "subscriptions": {
      "legacyCrmObjects": [ { "subscriptionType": "contact.creation", "active": true } ],
      "hubEvents":        [ { "subscriptionType": "contact.privacyDeletion", "active": true } ]
    }
  }
}
```

| Array | Holds | Payload `subscriptionType` |
|---|---|---|
| `crmObjects` | new format: `{"subscriptionType":"object.creation","objectType":"contact"}` | `object.creation` + `objectTypeId: "0-1"` |
| `legacyCrmObjects` | classic: `contact.creation`, `contact.propertyChange` (+`propertyName`), `deal.deletion`… | `contact.creation` |
| `hubEvents` | `contact.privacyDeletion`, `conversation.*` only | same |

Current `app/api.py` accepts only `contact.creation` → keep it in `legacyCrmObjects`, or also accept `object.creation`+`objectTypeId=="0-1"`. New-format fields: D/apps/legacy-apps/public-apps/create-generic-webhook-subscriptions.

### Semantics

| Item | Value | Source |
|---|---|---|
| Scope | **app-level**: one `targetUrl` for every installed portal; payload has `portalId` + `appId` | D/api-reference/latest/webhooks/guide (legacy doc; project config is also one file per app) |
| Body | JSON array, <100 events per request | webhooks/guide |
| Fields | `objectId, eventId (not unique), subscriptionId, portalId, appId, occurredAt (ms), subscriptionType, attemptNumber, changeSource, sourceId` | webhooks/guide; request-validation example |
| Ordering / dupes | no ordering guarantee; duplicates possible → dedupe on `(portalId, objectId, subscriptionType)` | webhooks/guide |
| Concurrency | 10 in-flight per installing account (legacy doc); `maxConcurrentRequests` in file | webhooks/guide; configure-webhooks |
| Timeout | 5 s | webhooks/guide |
| Retries | up to 10 over 24 h on connection fail, timeout, **any 4xx or 5xx** | webhooks/guide |
| Rate limits | webhook POSTs do not count against API limits; max 1000 subscriptions/app | webhooks/guide |
| Settings cache | changes may take up to 5 min | webhooks/guide |
| Management API | `/app-webhooks/2026-09/{appId}/...` + `hapikey`: **legacy public apps only**; projects use the file | webhooks/guide (warning banner) |

### Signature v3, still current (D/apps/developer-platform/build-apps/authentication/request-validation)
Headers `X-HubSpot-Signature-v3`, `X-HubSpot-Request-Timestamp` (ms). Older `X-HubSpot-Signature` + `X-HubSpot-Signature-Version` (v1/v2) still sent for backwards compat.
1. Reject if timestamp older than **5 min** (300000 ms).
2. URI = full `https://host/path?query`; drop fragment; in the query string decode only `%3A %2F %3F %40 %21 %24 %27 %28 %29 %2A %2C %3B`.
3. `base64(HMAC_SHA256(client_secret, method + uri + raw_body + timestamp))`, UTF-8.
4. Constant-time compare.
```python
import base64, hashlib, hmac, re, time
_DEC = {"%3A":":","%2F":"/","%3F":"?","%40":"@","%21":"!","%24":"$","%27":"'","%28":"(","%29":")","%2A":"*","%2C":",","%3B":";"}
def hs_v3_ok(method, uri, raw_body: bytes, ts: str, sig: str, secret: str) -> bool:
    if not ts or not sig or time.time() * 1000 - int(ts) > 300_000:
        return False
    uri = uri.split("#")[0]
    if "?" in uri:
        p, q = uri.split("?", 1)
        uri = p + "?" + re.sub("|".join(_DEC), lambda m: _DEC[m.group(0)], q)
    msg = method.encode() + uri.encode() + raw_body + ts.encode()
    exp = base64.b64encode(hmac.new(secret.encode(), msg, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(exp, sig)
```
Sign the **raw** body bytes (the Node sample re-serializes with `JSON.stringify`, which is fragile).

## 3. OAuth

| Step | Detail | Source |
|---|---|---|
| Authorize | `https://app.hubspot.com/oauth/authorize?client_id=…&scope=<space-sep>&redirect_uri=…[&optional_scope=…][&state=…]` | D/apps/developer-platform/build-apps/authentication/oauth/working-with-oauth |
| Portal-pinned | `https://app.hubspot.com/oauth/{portalId}/authorize?…` | working-with-oauth |
| Callback | `?code=…[&state=…]` or `?error=…&error_description=…`. Code is single-use, short-lived (`AUTHORIZATION_CODE_EXPIRY` log) | working-with-oauth; D/api-reference/latest/authentication/manage-oauth-tokens |
| Token | `POST https://api.hubapi.com/oauth/2026-09/token`, form-urlencoded: `grant_type=authorization_code, code, redirect_uri, client_id, client_secret` (guide examples use host `api.hubspot.com`; OpenAPI server is `api.hubapi.com`) | D/api-reference/latest/authentication/manage-oauth-tokens; D/api-reference/latest/authentication/oauth-tokens/refresh-oauth-token |
| Response | `{token_type, access_token, refresh_token, hub_id, scopes[], expires_in: 1800}` → **portalId = `hub_id`**, no extra call | manage-oauth-tokens |
| Lifetime | access 30 min; refresh long-lived (no expiry stated). No max token size → store as `text` | manage-oauth-tokens |
| Refresh | same endpoint, `grant_type=refresh_token, refresh_token, client_id, client_secret` | manage-oauth-tokens |
| Introspect | `POST /oauth/2026-09/token/introspect` form: `client_id, client_secret, token_type_hint=access_token\|refresh_token, token` → `active, hub_id, user_id, app_id, scopes, expires_in, is_private_distribution…` | manage-oauth-tokens; D/api-reference/latest/authentication/oauth-tokens/token-introspect |
| Revoke | `POST /oauth/2026-09/token/revoke` form: `client_id, client_secret, token, token_type_hint` | D/api-reference/latest/authentication/oauth-tokens/revoke-token |
| Errors | RFC 6749: `{"error":"invalid_grant","error_description":…,"status":"BAD_REFRESH_TOKEN",…}` | manage-oauth-tokens |
| Aliases | `/oauth/v3/token[/introspect\|/revoke]` = same ops (operationIds map both) | D/api-reference/legacy/authentication/manage-oauth-tokens |
| v1 | `/oauth/v1/token`, `GET /oauth/v1/access-tokens/{token}`, `DELETE /oauth/v1/refresh-tokens/{token}` **deprecated Feb 16 2027** | D/api-reference/legacy/authentication/oauth-tokens/v1/guide |
| client_credentials | app-level token, only for webhooks journal API (`developer.webhooks_journal.*` scopes), no refresh token | manage-oauth-tokens; D/apps/developer-platform/build-apps/authentication/overview#client-credentials |

New requirements: app appears in Connected Apps only after the token exchange; tokens carry account-wide scopes, not the installer's user permissions (unless `isUserLevel`); certification forbids asking users to paste codes/tokens and requires refresh without user involvement (working-with-oauth; D/apps/developer-platform/list-apps/apply-for-certification/certification-requirements).

## 4. Uninstall

| Mechanism | Detail | Source |
|---|---|---|
| Push webhook on uninstall in `webhooks-hsmeta.json` | **None documented.** No uninstall subscription type in project webhooks or classic list | D/apps/developer-platform/add-features/configure-webhooks; D/api-reference/latest/webhooks/guide |
| Webhooks journal (pull) | `POST /webhooks-journal/subscriptions/2026-09` with client_credentials token: `{"subscriptionType":"APP_LIFECYCLE_EVENT","eventTypeId":"4-1916193","properties":[…]}` (`4-1909196` = install). Then poll `GET /webhooks-journal/journal/2026-09/earliest\|latest\|offset/{o}/next` → `url` to a JSON file. Retention 3 days | D/api-reference/latest/webhooks-journal/subscriptions/guide; D/api-reference/latest/webhooks-journal/journal-entries/guide |
| Journal event | `{"type":"app_lifecycle_event","action":"APP_INSTALL"\|…,"portalId":…,"eventTypeId":"4-1916193","properties":{"hs_app_id","hs_app_install_level","hs_initiating_user_id","hs_user_id"}}` | D/api-reference/latest/webhooks-journal/guide |
| Refresh fails | HubSpot feedback: on 100% 401s and failed refresh, "consider the app uninstalled and stop making requests until re-auth" → treat `invalid_grant`/`BAD_REFRESH_TOKEN` as uninstall | certification-requirements |
| App-initiated uninstall | `DELETE https://api.hubapi.com/appinstalls/2026-09/external-install` with the portal's access token (`oauth` scope) → 204; admins emailed. **Certification requires** using it when a user disconnects in your app (demo video) | D/api-reference/latest/app-management/app-uninstalls/guide; certification-requirements |

Data deletion on uninstall: **UNCONFIRMED.** No developers.hubspot.com page sets a delete-within-N-days rule. Documented: listing needs live Privacy Policy + ToS URLs and an accurate *Shared data* table; setup guide must explain "how disconnecting and uninstalling might affect users' HubSpot accounts and data" (D/apps/developer-platform/list-apps/listing-your-app/app-marketplace-listing-requirements; certification-requirements). Binding terms live in the Technology Partner Program Agreement (legal.hubspot.com, not read). Practical: on uninstall delete tokens + that portal's leads/jobs; subscribe to `contact.privacyDeletion` and purge that contact.

## 5. Contact properties on install

| Op | Endpoint | Body | Source |
|---|---|---|---|
| Group | `POST /crm/properties/2026-09/contacts/groups` | `{"name":"sentinel","label":"Sentinel","displayOrder":-1}` (`name`,`label` required) | D/api-reference/latest/crm/properties/property-groups/create-property |
| Property | `POST /crm/properties/2026-09/contacts` | `groupName, name, label, type, fieldType` required | D/api-reference/latest/crm/properties/guide |
| Batch | `POST /crm/properties/2026-09/contacts/batch/create` | `{"inputs":[…]}` | D/api-reference/latest/crm/properties/batch/create-properties |
| Legacy path | `/crm/v3/properties/contacts[/groups]` still served | | D/developer-tooling/platform/versioning |

Type pairs (properties/guide): `number/number`, `string/text|textarea`, `enumeration/select|radio` (options need `label, value, displayOrder, hidden`), `datetime/date`, `bool/booleancheckbox`.
```json
{"groupName":"sentinel","name":"sentinel_tier","label":"Sentinel tier","type":"enumeration","fieldType":"select",
 "options":[{"label":"VIP","value":"VIP","displayOrder":0,"hidden":false},
            {"label":"HOT","value":"HOT","displayOrder":1,"hidden":false},
            {"label":"COLD","value":"COLD","displayOrder":2,"hidden":false}]}
```
Scope `crm.schemas.contacts.write`; API tier FREE for all hubs (OpenAPI `x-hubspot-product-tier-requirements`). Make install idempotent: treat 409 (already exists) as success. **UNCONFIRMED** (409 code not on these pages).
Custom property limit per tier is **not on developers.hubspot.com** (points to the product catalog). Check at runtime: `GET /crm/limits/2026-09/custom-properties` → `overallLimit, overallUsage`, per-object `limit, usage` (D/api-reference/latest/crm/limits-tracking/guide).

## 6. Tasks API (D/api-reference/latest/crm/activities/tasks/guide)

`POST /crm/objects/2026-09/tasks` (legacy `/crm/v3/objects/tasks`)
```json
{
  "properties": {
    "hs_timestamp": "2026-12-11T12:00:00Z",
    "hs_task_subject": "Sentinel VIP lead: call within 24h",
    "hs_task_body": "Score 82 (VIP). Reason: …",
    "hs_task_status": "NOT_STARTED",
    "hs_task_priority": "HIGH",
    "hs_task_type": "CALL",
    "hubspot_owner_id": "<contact.hubspot_owner_id>"
  },
  "associations": [
    { "to": { "id": 101 }, "types": [ { "associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 204 } ] }
  ]
}
```

| Field | Rule |
|---|---|
| `hs_timestamp` | **required**, due date, ms epoch or ISO UTC |
| `hs_task_status` | `COMPLETED` \| `NOT_STARTED` (table). The same page's example uses `WAITING`, an inconsistency |
| `hs_task_priority` | `LOW` \| `MEDIUM` \| `HIGH` |
| `hs_task_type` | `EMAIL` \| `CALL` \| `TODO` |
| `hubspot_owner_id` | owner `id`, not `userId` (D/api-reference/latest/crm/owners/guide). Copy from contact property `hubspot_owner_id`; if empty → leave unassigned |
| Association | **204 = task→contact**, `HUBSPOT_DEFINED` (D/api-reference/latest/crm/associations/associate-records/guide). Existing task: `PUT /crm/objects/2026-09/tasks/{id}/associations/contacts/{contactId}/204` |
| Scopes | `crm.objects.contacts.read` + `crm.objects.contacts.write` |
| Tier | FREE for all hubs (D/api-reference/latest/crm/activities/tasks/create-task) |

## 7. Marketplace + testing

### Listing minimums (D/apps/developer-platform/list-apps/listing-your-app/app-marketplace-listing-requirements)
- OAuth as sole auth; single app ID / client ID.
- **≥3 active installs**: unique production portals, unaffiliated with you, successful OAuth API calls or signed webhook deliveries in the last 30 days.
- Only scopes the app uses; Technology Partner Program Agreement accepted; no classic CRM cards; no unsupported platform version.
- Live URLs: setup docs, install button, support, ToS, privacy policy (≤250 chars); *Shared data* matches scopes (read+write = bi-directional); pricing matches website; ≥1 support contact.
- AI connectors (primarily connect HubSpot to external gen-AI tools) must be user-level or use HubSpot's MCP server. Sentinel uses Gemini internally; whether review classes it as an "AI connector" is **UNCONFIRMED**.
- Review: initial ≤10 business days, whole process ≤60 days; one app in review at a time.

Certification (optional, D/apps/developer-platform/list-apps/apply-for-certification/certification-requirements): listed ≥6 months, ≥60 active installs, verified domain (DNS TXT, D/apps/developer-platform/build-apps/manage-apps-in-hubspot#verified-domains), >95% API success, refresh before expiry, uninstall-API demo video, security questionnaire, renew every 2 years.

Unverified install UX: no verified domain → warning banner; user may need to type "I accept the risk" (manage-apps-in-hubspot).

Rate limit (marketplace OAuth): **110 requests / 10 s per installing portal**, excl. CRM Search; the API-limit-increase add-on does not apply (D/developer-tooling/platform/usage-guidelines). Doc text names 2025.2/2026.03; 2026.09 assumed same.

### Test accounts
| Item | Detail | Source |
|---|---|---|
| Dev account | any standard HubSpot account (free ok) → **Development** menu. Access: Super Admin, Developer seat, or *Developer tools access* permission | D/getting-started/account-types; D/apps/developer-platform/developer-seats |
| Developer test accounts | ≤10 per standard account; free, 90-day Enterprise trials; expire after 90 days with no API calls | D/getting-started/account-types |
| Configurable test accounts | `hs test-account create [--config-path f.json]`; per-hub tier (`marketingLevel, salesLevel, serviceLevel, contentLevel, opsLevel`). Needs platform ≥2025.2, CLI ≥8.3.0. Doc shows `PROFESSIONAL`; `STARTER` value **UNCONFIRMED** (doc mentions a "Starter portal" config) | D/developer-tooling/local-development/configurable-test-accounts |
| Test install | Project → app → **Distribution** → *Add test install(s)* → Install → tick "unverified app" → Connect app | D/apps/developer-platform/build-apps/create-an-app |
| `hs project dev` | UI-extension preview only; Chrome 142+ asks for local-network permission | create-an-app; project-commands |

## 8. 2025–2026 changes that break an older design

| Change | Impact on Sentinel | Source |
|---|---|---|
| No new legacy private/public apps | single-portal private-app token + UI webhook settings no longer creatable → project app | changelogs above |
| Service keys replace private-app tokens for one-account REST | **cannot** receive webhooks or run UI extensions; combined cap 100 project apps + service keys + MCP connectors per account | D/apps/developer-platform/build-apps/authentication/account-service-keys |
| Static auth | private, 1 standard portal at a time → no good for many portals | manage-apps-in-hubspot |
| Webhook config moved to `webhooks-hsmeta.json` | `/app-webhooks/…` + `hapikey` API works only for legacy public apps; target URL change = `hs project upload` | configure-webhooks; webhooks/guide |
| Webhooks journal (client_credentials, per-portal subscriptions, pull) | only documented source of install/uninstall events | webhooks-journal/guide |
| Date-versioned REST (`/2026-09/`) | `/crm/v3/...` still served; move during next upgrade | versioning |
| OAuth v1 deprecation Feb 16 2027 | use `/oauth/2026-09/token` + `/token/introspect`, not `/oauth/v1/access-tokens/{token}` | v1 guide |
| 2025.1 sunset Aug 1 2026, 2023.2 Oct 1 2025; 2025.2 supported through Mar 2027 | start on `2026.09` | versioning; D/apps/developer-platform/build-apps/migrate-an-app/overview |
| Classic CRM cards dead since Jun 16 2025 | irrelevant (no cards) | listing requirements |
| `isUserLevel` (2026.09) | keep `false` (account-level) for background scoring | versioning; D/apps/developer-platform/build-apps/authentication/user-level-apps |

## Commands for when an account exists

```bash
# prerequisites: Node 22 LTS (CLI page says >=20; versioning page says platform 2025.2 raised the Node minimum to 22)
npm install -g @hubspot/cli@latest
hs --version                                   # expect >= 8.19.0
hs account auth                                # paste Personal Access Key (Development > Keys)

# create
hs project create --name sentinel-hubspot --dest ./hubspot-app \
  --platform-version 2026.09 --project-base app \
  --distribution marketplace --auth oauth --features webhooks
cd hubspot-app
# edit: hsproject.json (platformVersion), src/app/app-hsmeta.json (uid, scopes, redirectUrls),
#       src/app/webhooks/*-hsmeta.json (uid, targetUrl = public HTTPS of POST /hubspot/webhook)
hs project validate

# upload + deploy (auto-deploy is on by default for new projects)
hs project upload
hs project list-builds
hs project deploy                              # only if auto-deploy is off / --skip-auto-deploy used

# credentials -> .env (HUBSPOT_CLIENT_ID, HUBSPOT_CLIENT_SECRET)
hs project open                                # Project Components > app > Auth tab

# test portal (Starter-like)
hs test-account create --config-path ./starter-portal.json   # or UI: Development > Testing > Test Accounts
#   starter-portal.json: {"accountName":"sentinel-starter","description":"qa","salesLevel":"STARTER","marketingLevel":"STARTER"}  (STARTER value unconfirmed)

# install into test portal
#   UI: Development > Projects > sentinel-hubspot > app UID > Distribution > Add test install(s) > Install > Connect app
#   or browser: https://app.hubspot.com/oauth/<testPortalId>/authorize?client_id=<id>&scope=crm.objects.contacts.read%20crm.objects.contacts.write%20crm.schemas.contacts.write&redirect_uri=<callback>
# real (non-test) portals: Distribution > Begin publishing > sign AUP first (25-install cap until listed)

# observe
hs app logs --type oauth-authorization
hs app logs --type webhooks --tail
```

## Summary

1. Build a **project app on `2026.09`**: `hsproject.json` + `src/app/app-hsmeta.json` (`distribution: marketplace`, `auth.type: oauth`) + `src/app/webhooks/*-hsmeta.json`. CLI 8.19.x: `hs project create → validate → upload` (auto-deploys) → `deploy`.
2. Scopes: `crm.objects.contacts.read`, `crm.objects.contacts.write`, `crm.schemas.contacts.write` (`oauth` added automatically). Tasks need only contacts read/write. All available on Free/Starter.
3. Install caps: 25 portals before listing; listing needs ≥3 active unaffiliated installs. `private` OAuth caps at 10.
4. Webhooks are app-level: one `targetUrl` for all portals, payload carries `portalId`/`appId`. `contact.creation` goes in `legacyCrmObjects` (or `object.creation`+`objectType: contact` in `crmObjects`).
5. Signature v3 unchanged: base64 HMAC-SHA256(secret, method+uri+body+timestamp), 5-min window, partial query decoding, constant-time compare. Any 4xx/5xx is retried up to 10× over 24 h.
6. OAuth: `app.hubspot.com/oauth/authorize`; tokens at `POST /oauth/2026-09/token` (`/oauth/v3/token` alias); access token lives 30 min; `hub_id` is in the token response; introspect at `/oauth/2026-09/token/introspect`. OAuth v1 dies Feb 16 2027.
7. Uninstall has no push webhook. Options: poll the webhooks journal for `APP_LIFECYCLE_EVENT` `4-1916193` (client_credentials), treat `invalid_grant` on refresh as uninstalled, and call `DELETE /appinstalls/2026-09/external-install` when the user disconnects (required for certification).
8. Properties: `POST /crm/properties/2026-09/contacts/groups` then `/contacts` or `/contacts/batch/create`. Check headroom with `GET /crm/limits/2026-09/custom-properties`.
9. Tasks: `POST /crm/objects/2026-09/tasks` with `hs_timestamp` (required) + subject/body/status/priority/type + `hubspot_owner_id` copied from the contact; association `HUBSPOT_DEFINED` **204**.
10. **Not confirmed:** data-deletion deadline on uninstall (it's in legal terms, not dev docs); per-tier custom property limits; `STARTER` value in test-account config; 409 on duplicate property; whether the CLI 8.19 default platform is still `2026.03`; whether review treats a Gemini-backed scorer as an "AI connector"; the journal doc lists `portalId` as required yet omits it in the APP_LIFECYCLE_EVENT example.
