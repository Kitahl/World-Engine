# World Engine 5.5.1 — ChatGPT Contract Handoff Bugfix

## Field failure

The GPT workflow instructed ChatGPT to send `mode="resume"`, while the Action schema connected to that GPT allowed only `execute`, `plan`, `context_only`, `capabilities`, and `bootstrap`. The request was rejected by client-side schema validation before reaching World Engine. A separate opening attempt invented `inspect` and correctly reached the backend's `PUBLIC_TURN_CAPABILITY_NOT_ALLOWED` guard. A hyphenated bootstrap namespace also violated the published request regex.

## Root cause

The installed World Engine backend and checked-in current schema already implemented `campaigns`, `new_game`, and `resume`. The private Custom GPT retained an older Action schema, while prose instructions assumed the newer lifecycle. The setup readiness test verified bootstrap shape but did not require the complete mode enum. The instructions also lacked a strict executable-schema preflight and made the post-bootstrap transition less explicit than the backend response.

## Correction

World Engine now returns the complete legal `context_only` request after a ready bootstrap or resume. The schema validator requires exactly the current eight modes. GPT instructions preflight each request against the connected tool schema, normalize namespaces, follow `next_request`, and consult capabilities before mutation. The Companion visibly identifies a schema without `resume` as stale.

The backend continues to fail closed for invented capabilities. No generic opening-scene mutation or narrative-authority bypass was added.

## User boundary

World Engine cannot edit a private Custom GPT configuration. Installing 5.5.1 deliberately marks the Action contract as changed. The player must once replace the old schema and instructions in GPT Builder and click Update. The Companion provides both current values from one setup screen.

## Verification scope

Automated gates cover bootstrap → context, resume → context, non-mutation, schema completeness, stale five-mode rejection, invalid namespace rejection, invented `inspect` rejection, instruction markers, OpenAPI export, package integrity, clean extraction, and the inherited full/headless suites. Live GPT Builder configuration remains an external manual boundary and is not claimed as automatically verified.
