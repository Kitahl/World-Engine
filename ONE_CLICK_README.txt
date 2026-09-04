WORLD ENGINE 5.4.0 — CHATGPT FIRST PLAY

1. Extract the complete ZIP to a normal writable folder.
2. Double-click START_WORLD_ENGINE.vbs.
3. World Engine opens one Companion window. The backend, HTTPS endpoint helper, and supervisor run hidden.
4. Local play needs no external tunnel. The Companion remains usable if external GPT access is unavailable.
5. If you want ChatGPT GPT Actions, the default account-free Cloudflare Quick connection is created automatically. Its URL is temporary/random. When its address or the Action contract changes, re-import the generated GPT Actions schema in GPT Builder.
6. In Companion, use Continue, New Game, or Campaigns. New Game creates a separate empty save; ChatGPT then creates the world and level-1 character inside it.
7. Press Play in ChatGPT. Its one setup screen copies CUSTOM_GPT_INSTRUCTIONS_V540.txt, the current Action schema, public URL, and World Engine Bearer key.
8. Music controls are in the Companion. The bundled procedural soundtrack is offline and starts only after you press Play.
9. Tell ChatGPT what world and character you want. resolveTurn mode=new_game allocates the save; mode=bootstrap performs bounded WEGEN-2.0 generation, validation, a 7-day dry-run, and atomic promotion; no Forge is required.

START_WORLD_ENGINE.bat is retained as a visible diagnostic/fallback launcher. Advanced users with an existing ngrok, named Cloudflare, or Tailscale setup can configure that stable provider separately; no copied ngrok key is required for the default route.

World Engine creates a distinct private operator key. It is not displayed or copied to the GPT/browser surface. See PERMANENT_ENDPOINT_GUIDE.md and MUSIC_GUIDE.md for details.
