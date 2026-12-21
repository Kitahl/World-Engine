# Live MyGPT QA — 2026-09-12

Status: release qualification pending. Authentication is restored. Routine
resume passes live presentation QA; native image generation still collapses
preceding text when it completes. The combined image/story/options gate has
NOT passed. A prompt-ordering regression pass is not proof of hosted UI behavior.

## Observed before repair

The isolated `Codex QA 2026-09-12` save was created and bootstrapped through the
actual custom GPT. Observation, dialogue, investigation, travel, save/resume and
remote-trade rejection reached the public API. The character Nyra Fen reached
Skyroot Escarpment. No other campaign was reset or overwritten.

The model sometimes omitted the separate options list. Routine resume triggered
an event-choice image, and an unrelated image titled `Halden: Shadows in Accord`
was recorded. That response contained an image without the playable story/list.

## Repairs

- The active prompt and returned presentation contract require novel-like story
  prose followed by `Available locations and actions` and Markdown bullets,
  including a free-form action invitation.
- Routine resume, observation, dialogue and ordinary menus do not automatically
  trigger an event-choice image.
- Image records require a server-issued cue integrity token and the observed
  native image title/description. Unrelated subject metadata is rejected. This
  validates metadata, not the image pixels or truthfulness of model observation.
- `/action-schema.json` provides the current public Action schema with the
  configured HTTPS server address for GPT Builder's Import from URL.
- The release inventory now includes previously omitted runtime modules,
  including `item_strategy`, and the presentation regression tests.

The surrounding regression selection passed 183 tests with one dependency
deprecation warning. The schema/import and release selection passed seven tests.
These are selected checks, not a complete release-suite result.

## Live retest and authentication recovery

GPT Builder accepted the updated instructions and imported schema, and showed
`GPT Updated`. The existing gameplay chat explicitly reports that a new chat is
required to use the new GPT version. A fresh chat then returned `Invalid World
Engine API key`. The current persistent launcher key fingerprint differs from
the older permanent-endpoint fingerprint. The exact cause of that key change
has not been established; a normal restart must retain an existing valid key.

After explicit user approval, the current World Engine credential was saved in
the private GPT's authentication settings without printing it. Builder showed
`GPT Updated`. The existing chat then resumed Nyra at Skyroot Escarpment; a fresh
chat resumed the same save successfully. No campaign was created or reset.

The fresh chat returned story prose and a separate `Available locations and
actions` list on routine resume, without an unnecessary image. Travel to Saint
Orra's Roadhouse committed successfully but the GPT reply contained only its
native scene image. No generated image receipt for this journey was found.

A second candidate changed source, installed directives and saved GPT
instructions to display authorized prose/list BEFORE calling image generation.
Four focused ordering/identity tests passed. During live travel to the Thornwake,
the browser did show the full story and list while the image was generating.
When generation completed, that text disappeared from the normal final reply,
leaving `Generated image: Road to the Thornwake` alone. This reproduces the
failure despite changing the order. Do not call this candidate a fix.

Read-only persisted evidence for the QA save confirms the Thornwake travel turn
completed at revision 9 -> 11. The browser described a journey exceeding five
days, with unchanged player provisions. This is not proof of a survival system:
current generated hunger/item policies target NPCs, and this run did not verify
automatic player food consumption. Do not invent starvation or supply costs.

The user has been offered a reliable separate `Show scene` reply workflow versus
retaining automatic native images with the observed limitation. That choice is
pending; a new renderer or API-based generation has not been authorized.

The next ordinary `I look around.` request produced durable prose and the
separate options list. Its persisted context-only receipt stayed at revision
11 -> 11. However, no Thornwake image record appeared even on this subsequent
turn. Deferred image recording is therefore still unverified/failed in this
live interaction, despite instructions describing it.

## Additional actual browser gameplay

The current QA conversation is
https://chatgpt.com/g/g-6a9e260a990c81919af5632f4b5b8d89-world-engine-5/c/6aa5f950-54fc-83e8-8213-316bd6ffcdbb .

- Market browse with "Don't buy anything yet" returned local stock and prices,
  retained the story/options layout and did not spend the 75 gp balance.
- Buying two Travel Provisions returned a 15.581844 gp charge and about ten
  minutes of game time. The subsequent equipment snapshot confirmed five
  provisions and a balance of 59.418156 gp (floating-point representation in
  storage: 59.418155999999996).
- The separate post-purchase snapshot stayed at revision 13 -> 13 and applied
  zero minutes. These receipts distinguish purchasing from inspecting items.
- The UI displays prices to six decimal places. That is presentation polish
  still needed, not evidence of duplicate charging or lost items in this run.

Visible ChatGPT timings were 12 seconds for fresh resume, 17 seconds for market
browse, 34 seconds for purchase plus equipment check, and 78 seconds for the
Thornwake travel/image reply. These are observed single samples, not throughput
benchmarks or worst-case guarantees.

Official documentation checked: [GPT Actions](https://developers.openai.com/api/docs/actions/introduction)
describes schema-driven external API calls and authentication;
[Image generation](https://learn.chatgpt.com/docs/image-generation) describes
native image requests and editing. Neither retrieved page established a
supported switch guaranteeing that text remains expanded after native image
generation in a custom GPT. The collapse finding above is from this specific
live browser test, not a claim that every ChatGPT configuration behaves so.

## Required completion

Resolve the native image delivery limitation with the user, verify the selected
workflow through the existing QA save, and verify next-turn image recording.
Complete source and freshly extracted ZIP gates must also pass. The first full
qualification timed out; its temporary-directory cleanup masked timeout output.
The test suite also launched a real Cloudflare tunnel from a disposable test
directory. The exact child was stopped without affecting the user's ngrok.
An unmocked `retry_endpoint()` in `BridgeResultConfidentialityTests._results`
has since been located; runner/isolation repairs are in progress.

Runner/isolation repair completed: the actual bridge test now mocks endpoint
setup; pytest blocks real Cloudflare/ngrok tunnel launches; verifier logs stream
durably with verbose test names; timeout termination is bounded and cleanup
diagnostics cannot mask the primary timeout; failed gates skip later work.
Sol's focused selection passed 24 tests. The parent independently ran the
current presentation/identity, timeout/cleanup, failed-gate and test-isolation
selection: **14 passed in 7.46 seconds**. These overlapping selections must not
be added together as a full-suite count. No fresh full package run was started.
