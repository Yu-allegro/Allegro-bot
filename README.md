# Allegro-bot

**Allegro-bot** is the QQ Official Bot delivery gateway and pure-Pillow card showcase renderer under `pjsek-tracker`.

> Upstream asset tracking and extraction modules are kept private and are not included in this repository.

## Overview

- **QQ Open Platform API v2 Gateway & Delivery** ([qqbot.py](qqbot.py))
  - Automatic `access_token` caching and proactive refresh
  - Persistent WebSocket gateway with heartbeat and exponential-backoff reconnect
  - One-time token binding (`ALLEGRO-*`, 15-minute TTL, owner-locked)
  - Chunked multipart upload (`upload_prepare` → `PUT` → `upload_part_finish` → `files`) with pipelined concurrency and rate-limit throttling
  - Built-in WebP-to-PNG/JPEG conversion and optional `ffmpeg` audio transcoding

- **Pure-Pillow Card Showcase Renderer** ([card_render.py](card_render.py))
  - Zero-browser, zero-Node.js pipeline producing `1200px` PNG cards with Python + Pillow
  - Unit accent borders with luminance-aware badge contrast
  - Untrained / trained 16:9 side-by-side layouts, single-art layouts (1★ / 2★ / Birthday), and dual-skill BloomFes cards
  - Optional local chibi avatars (alpha-cropped optical centering) and attribute icon badges with clean fallback

## Layout

```text
allegro-bot/
├── qqbot.py                       # QQ Bot API v2 client, C2C gateway & chunked delivery
├── card_render.py                 # Pure-Pillow card showcase PNG renderer
├── qqbot_credentials.example.json # AppID / AppSecret template
├── config.example.json            # Delivery concurrency & limits template
├── assets/README.md               # Optional local avatar & attribute icon conventions
├── examples/demo_render.py        # Sample showcase generator (with optional --push)
├── tests/                         # Offline unit tests
└── requirements.txt               # Python dependencies
```

## Setup

### 1. Install Dependencies

Requires Python 3.10+ (and optional `ffmpeg` on `PATH` for audio transcoding):

```bash
git clone https://github.com/Yu-allegro/Allegro-bot.git
cd Allegro-bot
python -m pip install -r requirements.txt
```

### 2. Configure Bot Credentials

1. Create a bot on the [QQ Open Platform](https://q.qq.com/qqbot/) and obtain your `AppID` and `AppSecret`.
2. Add your test QQ account under Sandbox / Internal Testers.
3. Copy the example configs (both runtime files are ignored by `.gitignore`):

```bash
cp qqbot_credentials.example.json qqbot_credentials.json
cp config.example.json config.json
```

Fill in `qqbot_credentials.json`:

```json
{
  "appid": "YOUR_QQ_BOT_APPID",
  "app_secret": "YOUR_QQ_BOT_APP_SECRET"
}
```

### 3. Verify & Bind

```bash
# Verify credentials and token exchange
python qqbot.py --check

# Start the WebSocket gateway and generate a one-time bind code (ALLEGRO-xxxx)
python qqbot.py --gateway
```

Send the generated bind code to the bot via QQ direct message. Once bound, sending any message (e.g. `状态`) returns the current gateway status.

### 4. Smoke Test & Sample Render

```bash
# Send a text ping to the bound user
python qqbot.py --test

# Render a sample showcase PNG to output/sample_card.png
python examples/demo_render.py

# Render and push directly via the bound bot
python examples/demo_render.py --push
```

## Programmatic Rendering

```python
from card_render import render_card_image

png_bytes = render_card_image(
    {
        "cardId": 1476,
        "characterId": 21,
        "character": "初音ミク",
        "cardName": "共に歩める未来",
        "rarity": "4★",
        "attr": "cute",
        "releaseAt": 1790665200000,
        "skillName": "大きな節目と軌跡",
        "desc": "5秒間 スコアが90%UP",
        "trainingSkillName": "これからの歩み",
        "trainingDesc": "5秒間 スコアが110%UP...",
    },
    normal_img_path="path/to/normal.png",
    trained_img_path="path/to/after_training.png",
    out_path="output/card.png",
)
```

See [assets/README.md](assets/README.md) for optional avatar and attribute icon placement.

## Systemd Unit Example (Linux)

```ini
[Unit]
Description=Allegro-bot QQ Official Bot Gateway
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/allegro-bot
ExecStart=/opt/allegro-bot/.venv/bin/python /opt/allegro-bot/qqbot.py --gateway
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

> Ensure CJK fonts (such as `fonts-noto-cjk`) are installed on headless Linux servers when rendering card images.

## Tests

```bash
python -m unittest discover -s tests -q
```

## Credits

- Card showcase layout inspired by `lunabot`
- Part of `pjsek-tracker` · [MIT License](LICENSE)
