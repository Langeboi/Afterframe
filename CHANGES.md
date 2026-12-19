# Changes in this snapshot

1. **Cluster retired.** The `afterframe/` multi-host deployment was removed. Solo is the only application. README, CLAUDE.md, LIBRARIES.md and the Solo README no longer point to it. Keep the previous ZIP if an existing Cluster installation still needs maintenance.
2. **Large files split, no behaviour change.**
   - `pulse_news.py` → `pulse_feeds.py` (feeds, article parsing, candidate pairs) + `pulse_news.py` (Ollama drafting and review). `pulse_news` re-exports the feed names, so `import pulse_news as news` keeps working.
   - `pulse_motion.py` → `pulse_materials.py` (colours, `mix`, `part`), `pulse_hardware.py` (device assemblies), `pulse_attention.py` (attention-math scenes) + `pulse_motion.py` (shot choice, capture, annotations). Every shot's geometry was checked as byte-identical against the old module.
   - `controller.produce` → `apply_settings`, `inspect_source`, `choose_audio`, `reuse_scene`, `prepare_transcript`, `render_checkpoint`, `render_clip` and `publish_episode`.
3. **Qwen 3 offered as an opt-in.** `qwen3:4b` and `qwen3:8b` can be chosen for TV/movie ranking (System → Qwen model) and for the Pulse writer. Requests to Qwen 3 send `think: false` so it answers with JSON directly. Automatic selection still picks Qwen 2.5. The Ollama 0.11.10 pin is unchanged because it already supports Qwen 3 and the `think` option.
4. **Simpler YouTube setup.** The **YouTube** page now has a setup checklist, and the Google OAuth client is added by choosing or pasting its JSON in the dashboard, so nothing has to be copied to the server. Desktop app clients are accepted and follow whatever loopback address and port Solo is opened on, so no redirect URI has to be registered and the "open Solo at the redirect origin" error is gone for local and SSH-tunnel use. Web clients and existing `client_secret.json` files keep working for HTTPS proxies. Saving a different client disconnects both channels. Clearer error messages name the exact fix.

Tests: `SMOKE=1 python3 -m unittest` in afterframe-solo (236 tests, including the EGL renders), `test_deploy` and `rtx2060` all pass. New test: `afterframe-solo/test_models.py`.
