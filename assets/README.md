# 本地可选图标与头像素材说明

为遵守版权与仓库轻量化原则，本仓库不内置游戏原画、角色 Q 版头像或属性图标。

如希望 `card_render.py` 自动加载角色头像和属性图标，可按以下命名放到本地对应目录（已在 `.gitignore` 中自动忽略）：

1. **角色 Q 版头像** → `assets/avatars/`
   - 文件名以两位角色编号开头：`01_xxx.png` ～ `26_xxx.png`（支持 `.png` / `.webp` / `.jpg`）
   - 若目录为空或缺失，渲染器会自动省略头像并保持标题左对齐。

2. **卡牌属性图标** → `assets/attributes/`
   - 文件名（不区分大小写）：`Cool.webp`、`Cute.webp`、`Happy.webp`、`Mysterious.webp`、`Pure.webp`（亦支持 `.png` / `.jpg`）
   - 若对应图标不存在，渲染器会自动回退为纯色属性胶囊。
