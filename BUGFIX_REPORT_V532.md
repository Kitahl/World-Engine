# World Engine 5.3.2 schema-refresh bug report

## Defect

The checked-in 5.3.1 OpenAPI source exposed `mode="bootstrap"` and top-level `campaign_setup`, but Companion copied `%LOCALAPPDATA%\WorldEngine\openapi_actions_PERMANENT.json` after checking only that it parsed as OpenAPI. A persistent 5.2 export therefore remained acceptable to the desktop and could be pasted into a saved GPT. ChatGPT then correctly rejected bootstrap client-side because its imported tool contract contained only `execute`, `plan`, `context_only`, and `capabilities`.

The campaign bootstrap implementation was not the fault. The exported client schema was stale.

## Correction

5.3.2 regenerates the persistent schema from the current installation at Companion bootstrap and immediately before the Copy Schema action. It fails closed unless the schema has OpenAPI 3.1, the `resolveTurn` operation, `bootstrap` in the request mode enum, and top-level `campaign_setup`. Both install-local and persistent copies are atomically replaced.

The Action contract receives a canonical SHA-256 fingerprint independent of the endpoint URL, while the exact imported server URL is tracked and acknowledged separately. Persistent setup tracks both values. A mismatch marks every endpoint provider as requiring a GPT update and cannot be cleared merely by restarting or reusing the same hostname. The confirmation path records the exact current digest and server URL. Unique atomic temporary files and a dedicated in-process/cross-process schema lock serialize refresh, endpoint configuration, and acknowledgement.

Capability discovery also returns a `special_public_modes.bootstrap` descriptor explaining that bootstrap is not a capability and requires an empty intent list and no actor fields.

## Required user boundary

World Engine cannot edit a Custom GPT stored in the user's ChatGPT account. After installing 5.3.2, an existing saved GPT needs one manual update: Companion → Play in ChatGPT → **B. Copy Action Schema** → replace the old Action schema in GPT Builder → **Update**. No OpenAI API key is involved.

## Verification claim

Automated verification covers stale 5.2 replacement (including legacy setups without Companion state), identical-URL contract upgrades, server-URL drift, exact digest/URL binding, concurrent thread/process writers, refresh-versus-acknowledgement, sticky quick/permanent provider state, fail-closed malformed source handling, the precise bootstrap request model, capability metadata, source tests, and clean-extracted ZIP tests. Live mutation of account-owned GPT Builder settings remains unverified and intentionally manual.