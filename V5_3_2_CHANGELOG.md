# World Engine 5.3.2 changelog

World Engine 5.3.2 is a full Windows schema-refresh bug-fix release over 5.3.1.

## Fixed

- Companion no longer copies a merely parseable persistent Action schema. It regenerates the schema from the running installation and validates the exact `resolveTurn` bootstrap contract first.
- Generated schemas carry a canonical contract SHA-256 plus a separately acknowledged server URL, so either contract or address drift requires an update.
- A saved GPT is marked **Update required** whenever its acknowledged contract digest differs from the current engine, even if the endpoint URL did not change.
- The warning remains sticky for Quick Tunnel, named Cloudflare, ngrok, and Tailscale configurations—including legacy setups without Companion state—until the user confirms the GPT Builder update.
- Unique atomic temporary files and a dedicated thread/cross-process schema lock prevent startup, Companion, and acknowledgement races.
- Schema acknowledgement is bound to the exact current digest and stored in version-2 GPT setup state.
- Capability discovery now identifies bootstrap as a special `resolveTurn` mode, never as a capability or intent.
- GPT instructions include the exact top-level `campaign_setup` request shape and remain within the 8,000-byte Builder limit.

SQLite schema 24, WEGEN-2.0, PBEM-2.2, NRP/NQR-1.2, the five public Actions, and WE-DESKTOP-5.1.0 are unchanged.