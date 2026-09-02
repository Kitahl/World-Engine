# World Engine 5.3.0 Bug-fix Report

## Fixed

1. ChatGPT setup was fragmented across launcher output, Settings, files, and tunnel-specific controls.
2. The Companion could copy the schema and URL but not the exact World Engine Bearer key or active GPT instructions.
3. A saved Custom GPT could play only after Forge created a world; the five-Action contract had no first-play route.
4. The default campaign swallowed a requested title because it was pre-created and `ensure_campaign` is intentionally insert-only.
5. Generator-scale maximum counts were accepted by the public request but could fail the mandatory dry-run after expensive work.
6. Setup completion had no saved Custom GPT destination for direct later launch.
7. Normal UI still exposed or referenced Forge/tunnel concepts that players did not need.

## Resolution

The setup bridge is finite and non-reflective; first play uses a closed `campaign_setup` object inside `resolveTurn(mode="bootstrap")`; bootstrap promotion atomically applies the generated title; and public counts use a smaller fully exercised envelope while the operator generator retains its wider limits.

## Boundaries not claimed by automated tests

- Live external ChatGPT Builder configuration and its private authentication settings.
- Continued stability of ChatGPT's `/g/<slug>` and `/gpts/editor` URLs.
- Live Cloudflare/ngrok/Tailscale networking on the user's machine.
- Physical clipboard behavior, browser focus, screen readers, and display-specific rendering.

