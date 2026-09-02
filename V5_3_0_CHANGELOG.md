# World Engine 5.3.0 — ChatGPT First Play

- Adds one `Play in ChatGPT` entry point and a single setup dialog.
- Copies the active GPT instructions, endpoint-bound Action schema, public URL, and World Engine Bearer key through finite native bridge actions. The key is never displayed or returned to JavaScript.
- Saves and opens only a strictly validated `https://chatgpt.com/g/...` Custom GPT link.
- Adds `resolveTurn(mode="bootstrap")` inside the existing five-Action surface so ChatGPT can create the first validated world and player character without Forge.
- Adds bounded world title, premise, tone, magic, player name, and player concept inputs.
- Runs static validation, a seven-day simulation dry-run, and atomic promotion before returning `status="ready"`.
- Persists the requested campaign title atomically with generated bootstrap content.
- Rejects operator-scale public generation counts before work begins; the exact accepted maximum is regression-tested.
- Retains operator authoring internally while removing Forge and tunnel/provider plumbing from the normal player path.

