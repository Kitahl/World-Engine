# Fastest way to play

1. Run `START_WORLD_ENGINE.bat`.
2. In Companion, press **Play in ChatGPT**.
3. On the one setup screen, press **Prepare**, then **Open GPT Builder**.
4. Use the four copy buttons for Instructions, Public URL, Action schema, and World Engine access key. In GPT Builder choose Action authentication **API Key → Bearer** and paste the World Engine key.
5. Save the GPT, paste its `https://chatgpt.com/g/...` link back into Companion, confirm setup, and press **Save & play in ChatGPT**.
6. In ChatGPT, say what world and level-one character you want. ChatGPT calls `resolveTurn` in bootstrap mode; World Engine returns the real actor only after validation and dry-run pass.
7. Keep playing in that ChatGPT conversation. Future Companion launches use **Play in ChatGPT** to open the saved GPT directly.

No OpenAI API key is used. The only key in setup is a local World Engine Bearer key that authorizes your GPT to reach your running World Engine instance.

