# Allegro-bot

QQ Official Bot C2C delivery framework & pure-Pillow card renderer under `pjsek-tracker`.

Note: This project is for reference and learning purposes only, and is **not** a completely deployable application.

- Upstream tracking and asset extraction pipelines are private and excluded.
- Missing configurations, master data, and game assets will not be provided.

### Modules

- `src/_common.py` — Shared atomic JSON I/O, UTF-8 chunk splitting, and status timestamp helpers.
- `src/qqbot.py` — QQ Open Platform API v2 client, C2C WebSocket gateway, one-time token binding, and chunked multipart delivery.
- `src/card_render.py` — Zero-browser pure-Pillow (`1200px`) card showcase renderer with cached fonts/masks/icons (layout inspired by `lunabot`).
- `src/mysekai_alert.py` — File-polling MySekai rare drop & birthday refresh alert watcher with `stat`-cached master lookups, C2C `烤森监听` command support, and optional Bark (iOS) JSON push delivery (`mysekai_bark_url`).

### Basic Setup

1. Install dependencies (Python >= 3.10 recommended):

   ```bash
   pip install -r requirements.txt
   ```

2. Copy the templates from `example_config/` to the repository root (`qqbot_credentials.json`, `config.json`) and fill in your bot credentials.
3. Supply any missing avatars (`assets/avatars/`), attribute icons (`assets/attributes/`), and upstream card payloads yourself.
4. Start the gateway:

   ```bash
   python src/qqbot.py --gateway
   ```

5. (Optional) To run the MySekai rare drop alert watcher, set `"mysekai_alert_enabled": true` in `config.json`, place your own normalized `data/mysekai-state.json` and `data/master.json`, and run:

   ```bash
   python src/mysekai_alert.py
   ```

### Tests

```bash
python -m unittest discover -s tests -q
```
