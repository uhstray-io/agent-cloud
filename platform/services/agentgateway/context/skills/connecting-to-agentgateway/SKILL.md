---
name: connecting-to-agentgateway
description: Connect Codex, Pi, an Orca-launched coding client, or the Freehand terminal to an approved gateway after identity enrollment, client support, and secure credential storage are confirmed.
---

# Connect a coding client to agentgateway

Author: Joseph A. Wisneski IV

## Scope and readiness

Start with a **read-only preview**. Choose Codex, Pi, or the Freehand terminal and the launch surface (standalone terminal, Orca terminal, or Orca structured chat). Prefer personal browser sign-in. This skill cannot enroll a person, issue credentials, or change permissions. Never request passwords, keys, authorization links, codes, or tokens in chat.

Get the current manifest through the operator's trusted channel outside the project. All examples below are fictional. Keep instance values in private configuration. Stop before edits or login if enrollment, client support, or an applicable value is missing.

| Manifest field | Confirm before setup |
|---|---|
| `provider_id` | The exact provider ID for this gateway, used consistently in client settings. |
| API URL | The complete approved API URL, including its path for the selected client flow. |
| `issuer`, resource and audience | Exact sign-in issuer, intended gateway resource and expected token audience for this registration. |
| `authorization_url`, `token_url`, `client_id` | The exact public-client registration for this client. |
| `scopes` | The exact registered scopes, including any scope needed for renewal. Copy them as supplied. |
| Redirect URI | The exact registered loopback URI, including port and path. |
| Coding models and context caps | The operator-designated catalog policy or narrower coding-model allowlist, plus the maximum context the gateway accepts for each eligible model. |
| Client support | The supported client version and whether terminal, OAuth, and structured-chat paths are each ready. |
| Enrollment and secure store | Confirmation that your stable account identity is enrolled with the intended model grants and that the client can use its approved secure credential store. |

Require HTTPS for the API, issuer, authorization and token URLs. Pin each complete URL, including port and path, to the approved combination of provider, registration, redirect and scopes. The registered loopback callback is the HTTP exception. Reject project-local overrides, guessed paths, URL credentials and redirects to unapproved destinations. If a destination or registration changes, stop before sending stored credentials. Ask the operator to verify the change and arrange fresh authorization.

Model discovery is per-person. The operator's manifest must designate whether the authenticated compatible catalog is the policy for coding models or provide a narrower coding-model allowlist. A picker may show only compatible text-chat models in the authenticated catalog, further restricted by any narrower manifest or client allowlist. Discovery does not grant access or change permissions. Keep image and decision models on their separate routes. Preserve the configured Qwen default while its exact ID remains eligible. An offline or cached list does not prove current access.

## Preview before connecting

1. Check the installed versions (`codex --version` or `pi --version`), active user configuration directory and any launcher overrides. Compare them with the manifest. Stop if the chosen integration or approved secure credential store is unavailable. Never enable file storage as a workaround. Operator-console access does not establish inference enrollment.
2. Compare provider IDs, profiles, models and credential bindings locally without displaying secrets. Reuse an exact match. Stop on conflicting or unknown ownership, a built-in provider collision, an embedded credential, duplicate fields or a different stored identity. Preserve other logins, defaults, service keys and models.
3. Show a sanitized proposed diff, scope and undo for the chosen client. A dry preview ends here without writing, launching login or sending a request. For example, “Add provider `demo` at `https://gateway.example.invalid/v1/sso` to user `config.toml` and select `example-coder` only in `team.config.toml`. Leave the current default intact. Undo by removing these two additions.” Include the approved registration, redirect, scopes and limits for the real preview. Omit session URLs and credential contents.
4. Obtain explicit approval for each install or configuration edit, naming the exact files. Back up only non-secret configuration privately with owner-only access. Never copy a credential store or `auth.json`. Recheck the original for concurrent changes, merge only missing entries and parse the result before launch. Never replace an entire provider table or JSON file with an example.

## Codex

Codex CLI 0.179.0 was checked with the Responses API. Merge the provider into the user configuration and put the default selection in a separate named profile. Add `model_catalog_url` only after the operator approves that exact HTTPS URL and confirms it has the same origin as the API URL. It must be the manifest's API URL with `/models` appended. Substitute the approved provider ID in both table names and the profile. Use the operator's coding model and context cap in place of the example values.

```toml
# $CODEX_HOME/config.toml
[model_providers.demo]
name = "demo"
base_url = "https://gateway.example.invalid/v1/sso"
model_catalog_url = "https://gateway.example.invalid/v1/sso/models"
wire_api = "responses"

[model_providers.demo.gateway_oauth]
credentials_store = "keyring"
authorization_url = "https://id.example.invalid/authorize"
token_url = "https://id.example.invalid/token"
client_id = "demo-public"
scopes = ["scope-a", "scope-b"]
redirect_port = 56001
```

Codex CLI 0.177.4 accepts `credentials_store = "keyring"` in strict configuration checks. Confirm that the operating system can store and retrieve credentials securely before login. Stop if the keyring is unavailable.

For this example, the registered redirect is exactly `http://127.0.0.1:56001/callback`. Set `redirect_port` to the registered port. Stop if the client's full callback URI differs from the registration.

```toml
# $CODEX_HOME/team.config.toml
model = "example-coder"
model_provider = "demo"
model_context_window = 8192
```

After approval, start `codex -p team` from a trusted, clean directory. The profile model stays the default; discovery does not rewrite it. Check the selected provider and model. Follow the native gateway browser prompt on the machine receiving the loopback callback. Cancel if the client requests a key. Never combine `gateway_oauth` with `env_key` on one provider.

In a supported Codex CLI session, `/model` displays compatible catalog entries from `models[].slug`. The operator-designated catalog policy and any narrower client allowlist still apply. Select an entry with `s`; that selection lasts for the session only. Reopen the terminal session to fetch the catalog again. Do not delete caches. Confirm access with an authenticated request before treating the model as usable.

For an **existing authorized personal key** only, the user may explicitly choose a separate key setup before starting. Use the approved key API base in the provider table, omit the OAuth subtable entirely and set `env_key = "AGW_PERSONAL_KEY"` there only if that environment variable is already supplied securely. Keep the same profile selection. Never repurpose an OAuth entry or fall back after login fails.

For app-server, the CLI profile flag is refused. The following startup check uses a provider already defined in a **scratch** `CODEX_HOME/config.toml`, with a temporary `HOME`, fictional endpoints and no credentials. It validates configuration only.

```sh
codex app-server -c 'model_provider="demo"' -c 'model="example-coder"' --strict-config --print-startup-config
```

## Pi

### Browser mode (operator-approved OAuth release only)

Configure this only after the operator confirms that the installed Pi OAuth extension and version are supported, an approved secure credential store is available, and the person is enrolled. Use the public client registered for Pi, with the exact redirect `http://127.0.0.1:43127/callback`. Join the approved scopes with spaces. Set `models` to the literal JSON string `"discover"` to opt into dynamic discovery. The operator-designated catalog policy still restricts the picker, with any narrower manifest or client allowlist applied as well. Pi 1.8.0's SDK model refresh and logout were checked locally in a test harness with a memory-only store; this does not verify stock Pi credential storage, a released OAuth extension, a person's grant, or current access. Reauthenticate after changing the account binding. Do not use an offline cached list as access evidence.

```json
{
  "gateway": {
    "provider": "demo",
    "name": "demo",
    "baseUrl": "https://gateway.example.invalid/v1/sso",
    "oauth": {
      "authorizationUrl": "https://id.example.invalid/authorize",
      "tokenUrl": "https://id.example.invalid/token",
      "clientId": "demo-pi-public",
      "scope": "scope-a scope-b",
      "models": "discover"
    }
  }
}
```

Once released and approved, select the configured provider in Pi's `/login` and follow its browser flow. Stop on a key prompt, missing extension, failed login or a picker that includes non-chat models for this provider. Never fall back to a key in OAuth mode.

After an authenticated refresh, Pi intersects its `chat_models` restriction with the returned `data[].id` values. The operator-designated catalog policy and any narrower manifest or client allowlist still apply. Verify the selected model with an authenticated request. If the binding changes, log out through the supported Pi flow and authenticate again before using the refreshed catalog.

### Existing personal key (explicit choice only)

For standalone Pi 1.8.0 with an already authorized personal key, merge only the provider entry into the active Pi agent directory's `models.json`. Do not duplicate a harness-managed provider. Keep existing IDs unchanged. Use the approved key API base and actual context and output limits. All numbers here are examples.

```json
{
  "providers": {
    "demo": {
      "baseUrl": "https://gateway.example.invalid/v1",
      "api": "openai-completions",
      "apiKey": "$AGW_PERSONAL_KEY",
      "models": [
        {
          "id": "example-coder",
          "contextWindow": 8192,
          "maxTokens": 1024
        }
      ]
    }
  }
}
```

Pi checks a runtime key, stored `auth.json` credentials, then `models.json` before provider environment credentials. Stop on a conflict. Use the `$NAME` form only for an existing, securely supplied variable. A bare name is a literal. Never pass a key on the command line or store one in a profile.

This checks the local standalone picker with extensions disabled. It cannot verify server grants or the managed harness.

```sh
pi --offline --no-extensions --no-mcp --no-tools --no-context-files --no-approve --list-models
```

For the standalone example, select `pi --provider demo --model example-coder` in a trusted directory after approval.

## Freehand terminal

Use only the operator-approved Freehand 0.1.5 terminal flow with its `gateway_session.py` runtime. Take the exact API URL ending in `/v1/sso` and issuer ending in `/application/o/inference/` from trusted operator instructions and the registered client manifest. The flow uses personal PKCE with its fixed callback and keeps the session in memory; it is text-only, has no tools, and does not change a saved profile. A ChatGPT-only connection labeled for the team does not establish gateway authentication. Do not infer the API, issuer or callback from that connection.

In the verified terminal session, `/models` refreshes the catalog and opens the picker, clearing the current chat. Save any needed chat output before refreshing. The catalog remains limited to compatible models allowed for the signed-in person. Verify access with an authenticated text-only request after selection. Closing the session ends use of that session; inspect the profile and secure-store diff to confirm the flow added no saved binding or credential.

## Verify each connection

1. For browser mode, check the sign-in origin, client, scopes and exact callback before consenting. Use the approved secure store only. Require successful client status. A callback HTTP 200 alone is insufficient. In a supported Codex app-server client, check `account/gatewayOAuth/read` for the expected provider and `status: succeeded`. The `required` flag describes policy only.
2. Use the client's authenticated gateway discovery or an operator-approved account view to verify the person's catalog (`GET` on the approved API base plus `/models`). If unavailable, stop and request operator verification. Never export tokens. When the manifest designates the authenticated catalog as policy, select only compatible coding models it returns; apply any narrower manifest or client allowlist. Check the effective context cap for the selected model. Exclude image and decision models such as `z-image-turbo` and `elephant-1` from coding pickers even when listed. Preserve their separate image and decision routes.
3. Ask the selected client to “Reply only READY. Use no tools.” Require `READY` and confirm the effective provider, model and personal account. Stop if the client silently selected another provider. Report status only, without logs, authorization links or headers.
4. In Orca, verify the executable, profile and user directory in a terminal first. The isolated evidence covers a CLI session only. Native structured chat remains unverified; use it only after the operator confirms support and it passes its own sign-in and model-reply check. A ChatGPT-only connection labeled for the team is not proof of gateway authentication. Do not assume an Orca-wide registry, change shared launch defaults or pass `-p` to app-server.

## Troubleshooting and rollback

| Symptom | Action |
|---|---|
| Issuer, endpoint, redirect, or API path differs from the manifest | Cancel before login or request. Remove no existing entry. Ask the platform admin to reconcile the exact registration. |
| Browser callback succeeds, then client status is failed or remains `notReady` | Do not declare success or send inference. Check the approved client registration, scopes, enrolled identity, and secure-store readiness with the platform admin. Do not switch to file-based credential storage. |
| Codex reports gateway sign-in failure after callback | Preserve existing credentials and settings. The synthetic default keyring path failed in one test, and the operating-system cause was not established. Stop for a supported secure-store fix. |
| Gateway returns 401, 403 or 429 | For 401, check the current account, secure store and renewal. For 403, ask the operator to verify enrollment, scope and model grant. For 429, wait for the applicable budget or rate limit to reset. Never switch identities to bypass a limit. |
| Pi lists a model locally but a request fails | Check the provider ID, approved API path, model and credential source. Keep the key path and browser path separate. |
| Orca terminal works but structured chat fails | Keep using only the verified terminal path. Report the structured-chat version and status to the platform admin. Do not add an unverified provider registry. |
| A model remains listed after its grant or binding changes | Refresh through the supported client flow and verify the authenticated catalog and request. Reauthenticate after changing the binding. If the model is still offered or the result is unclear, stop and ask the operator to reconcile the grant; do not bypass it with another identity. |
| A refreshed catalog has no usable model | Keep the previous configured Qwen default only if its exact ID is still allowed for the signed-in person under the operator-designated policy and any narrower allowlist. Otherwise stop and ask the operator to confirm the grant and catalog. Do not silently switch providers or identities. |

To undo an approved local edit, stop client requests and compare the current sanitized diff with the saved preview. Remove only the provider, profile, or model entry added by this setup, then restore the prior selection. Preserve unrelated edits and existing provider IDs. If the file changed since the edit or the diff contains an unexpected entry, stop before restoring. Do not delete a shared credential store or change its storage mode. Any provider-scoped sign-out or enrollment removal requires its own explicit approval and the platform's supported revocation procedure. Keep existing service keys in place.

For a discovery rollback, remove only the newly approved `model_catalog_url` or Pi `models: "discover"` setting and restore the prior profile default or static model list from the saved preview. Reopen the client and verify the previous allowed model is selected. Do not remove credentials or shared stores as part of rollback. Freehand's session refresh is not a saved configuration change; end the session, verify no profile or secure-store binding was added, and return to the prior approved client flow.
