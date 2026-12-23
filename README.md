# Allegro-bot

QQ Official Bot C2C delivery framework & pure-Pillow card renderer under `pjsek-tracker`.

Note: This project is for reference and learning purposes only, and is **not** a completely deployable application.

- Upstream tracking and asset extraction pipelines are private and excluded.
- Missing configurations, master data, and game assets will not be provided.

### Modules

- `src/_common.py` — Shared atomic JSON I/O, UTF-8 chunk splitting, and status timestamp helpers.
- `src/qqbot.py` — QQ Open Platform API v2 client, C2C WebSocket gateway, one-time token binding, and chunked multipart delivery.
- `src/card_render.py` — Zero-browser pure-Pillow (`1200px`) card showcase renderer with cached fonts/masks/icons (layout inspired by `lunabot`).
- `src/query_render.py` / `src/query_render_p2.py` — Zero-browser pure-Pillow (`1080px`) CN query card renderers covering card detail, song detail, event detail, personal profile/arrest, progress/B30, live event border, card box, honors, border forecast, and 5 local cultivation cards (layout info structure inspired by `Team-Haruki/Haruki-Drawing-API`, MIT).
- `src/sekai_query.py` / `src/sekai_query_p2.py` — CN-only PJSK personal query engine covering Phase 1 (`帮助`, `查卡`/`卡面`, `查曲`/`难度排行`, `活动`/`活动列表`, `个人信息`/`逮捕`, `进度`/`b30`, `榜线`/`sk`) and Phase 2 (`查箱`, `牌子`/`称号`, `榜线预测`, `打歌奖励`, `每日挑战`, `角色加成`, `羁绊`, `队长次数`, `cr任务`), with stat-cached masterdata mirror loader, multi-format local personal snapshot reader, CN collapsed honor wording recovery, honor/bonds badge asset resolution, and profile deck card thumbnails (command ergonomics and aliases referenced from `Team-Haruki/HarukiBot-Docs` & `Team-Haruki/Haruki-Cloud`, MIT).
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
