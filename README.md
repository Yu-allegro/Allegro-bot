# Allegro-bot

**Allegro-bot** 是隶属于 `pjsek-tracker` 的 **QQ 官方机器人单聊推送网关与纯 Pillow 卡牌展示图生成器**。

> 说明：本仓库仅公开 **QQ 机器人接入、口令绑定、分片投递与纯 Pillow 展示图渲染** 模块；上游游戏资源追踪与解包器属于私有项目，不包含在本仓库中。

## 核心能力

- **QQ 开放平台 API v2 单聊网关**（[qqbot.py](qqbot.py)）
  - 自动获取并缓存 `access_token`（到期前自动刷新）
  - WebSocket 长连接保活与断线指数退避重连
  - 一次性随机口令安全绑定（15 分钟过期，绑定后锁定 `user_openid` 防止覆盖）
  - 支持大文件分片三步上传（`upload_prepare → PUT → upload_part_finish → files`）与管线化并发准备 + 限频发送
  - 独立内置图片/音频格式适配（WebP 转 PNG/JPEG、可选调用 `ffmpeg` 转 MP3）

- **纯 Pillow 卡牌展示图生成器**（[card_render.py](card_render.py)）
  - 零浏览器 / 零 Playwright / 零 Node.js 依赖，纯 Python + Pillow 生成 `1200px` 展示图 PNG
  - 自动匹配组合主题色边框与浅/深背景文字反色对比度
  - 支持花前/花后 16:9 双图拼接、1★/2★/生日纪念单图展示、以及 BloomFes 双技能分隔排版
  - 支持从本地目录加载 Q 版角色头像（自动裁切透明边距光学居中）与属性图标（大小写不敏感匹配，缺失时自动回退纯色胶囊）

## 目录结构

```text
allegro-bot/
├── qqbot.py                       # QQ 官方机器人 API v2 客户端、网关与推送调度
├── card_render.py                 # 纯 Pillow PJSK 卡牌展示图生成器
├── qqbot_credentials.example.json # QQ 机器人 AppID / AppSecret 配置模板
├── config.example.json            # 投递并发与上限配置模板
├── assets/README.md               # 可选角色头像与属性图标放置说明
├── examples/demo_render.py        # 示例脚本：生成展示图（可选推到 QQ）
├── tests/                         # 离线单元测试（无外网依赖）
└── requirements.txt               # Python 依赖
```

## 快速搭建

### 1. 环境准备

- Python 3.10+（推荐 3.11 / 3.12）
- 如需音频自动转 MP3，可选安装 `ffmpeg` 并加入 `PATH`

```bash
git clone https://github.com/Yu-allegro/Allegro-bot.git
cd Allegro-bot
python -m pip install -r requirements.txt
```

### 2. 创建并配置 QQ 官方机器人

1. 前往 [QQ 开放平台](https://q.qq.com/qqbot/) 创建机器人，在 **开发设置** 获取 `AppID` 与 `AppSecret`。
2. 在同一页面的 **沙箱配置 / 内部体验号码** 中添加你自己的 QQ 号（无需上架即可私聊测试）。
3. 复制配置模板并填入凭据（`qqbot_credentials.json` 已在 `.gitignore` 中忽略，请勿提交到仓库）：

```bash
cp qqbot_credentials.example.json qqbot_credentials.json
cp config.example.json config.json
```

编辑 `qqbot_credentials.json`：

```json
{
  "appid": "你的AppID",
  "app_secret": "你的AppSecret"
}
```

### 3. 检查凭据并完成口令绑定

```bash
# 1) 验证凭据与 access_token（不发消息）
python qqbot.py --check

# 2) 启动 WebSocket 网关，控制台与 qqbot_state.json 会生成形如 ALLEGRO-xxxx 的绑定口令
python qqbot.py --gateway
```

在手机/电脑 QQ 上向你的机器人私聊发送该口令，收到「`Allegro-bot 绑定成功 ✅`」即完成绑定。之后发送「`状态`」可随时查看网关在线状态。

### 4. 发送测试消息与渲染示例图

```bash
# 发一条纯文本测试消息
python qqbot.py --test

# 本地生成一张示例卡牌展示图（output/sample_card.png）
python examples/demo_render.py

# 生成示例图并直接推送到已绑定的 QQ 单聊
python examples/demo_render.py --push
```

## 在代码中调用展示图生成器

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

可选本地图标放置方式请参考 [assets/README.md](assets/README.md)。

## Linux 服务器 `systemd` 常驻示例

如需在 Ubuntu / Debian 服务器后台常驻运行网关：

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

> 若服务器需渲染包含日文/中文字符的图片，请确保系统已安装 CJK 字体（例如 Ubuntu 可安装 `fonts-noto-cjk`）。

## 运行测试

```bash
python -m unittest discover -s tests -q
```

## 致谢

- 卡牌展示图视觉排版灵感来自 `lunabot`
- 本项目隶属于 `pjsek-tracker` 体系（[LICENSE](LICENSE)）
