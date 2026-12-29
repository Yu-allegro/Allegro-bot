# Allegro-bot 交接文档

## 2026-12-29 主数据刷新与烤森提醒可靠性修复

- 查询默认启用后台刷新（`query_master_swr`），过期数据可立即读取。主数据表共享有界缓存，合并并发请求，收到 ETag 304 时续期且不重写文件。协议还原器加锁复用。
- 关闭手机投递时保留队列。补发失败会记录告警，本轮继续采集新掉落，下轮再试。
- 离线测试 43 项通过，公开仓与全树脱敏检查均通过，未发现敏感信息泄漏。

## 2026-12-25 公开仓全树脱敏强化、历史字面敏感项清洗、跨进程暂停同步、原子写并发与胶囊边框 10.4× 提速（已推送 GitHub `main`）

- **改动要点**（严格零私有地址、零私有目录、零私密文件名）：
  1. **全树脱敏守卫与历史清洗**：清除测试与历史文档中的字面公网地址与私有目录字符串，并重写近 9 次提交历史彻底移除旧提交中的字面测试黑名单；新增 [tests/test_invariants_hardening.py](tests/test_invariants_hardening.py)，用通用公网 IPv4 正则与私有目录规则扫描全仓库所有受跟踪与未跟踪文件（覆盖 `src/`、`tests/`、`example_config/`、`README.md`、`HANDOVER.md`）。
  2. **逻辑对齐与并发安全**：[src/_common.py](src/_common.py) 新增 `format_beijing_time()` 与 `mkstemp` + 重试原子写 `atomic_write_bytes()`；[src/mysekai_alert.py](src/mysekai_alert.py) 同步北京时间格式并在每轮 `run_once()` 重载磁盘上的用户控制项（`paused`/`watch_ids`/`notify_empty`），防止运行中监听进程覆盖暂停指令；[src/sekai_query.py](src/sekai_query.py) 接入唯一临时文件原子写。
  3. **渲染提速与连接池防泄漏**：[src/query_render.py](src/query_render.py) 将 `_pill_border_image()` 像素循环替换为 C 层 `ImageChops.subtract` + `_PILL_BORDER_CACHE`（16 徽章冷跑 **`118.5 ms → 11.36 ms`（10.4×）**，热缓存 `0.023 ms`），并以模块级共享 `_HTTP_SESSION` 替换每工作线程泄漏的局部会话。
- **本次实测**：`py -3 -m unittest discover -s tests -q` **37/37 通过**（含全树脱敏扫描与 6 线程并发原子写压测）；全提交历史检索确认 0 私有地址与内部路径残留。
- **未验证**：未连接真实 QQ 通道收发消息。

## 2026-12-25 与 `pjsek-tracker` 跨仓漂移对账、补齐 Linux CJK 字体路径与自动脱敏回归守卫

- **跨仓对账结论**：逐文件比对 `pjsek-tracker` 与 `allegro-bot/src/` 全部 6 份共享模块（`sekai_query.py`、`sekai_query_p2.py`、`query_render.py`、`query_render_p2.py`、`card_render.py`、`mysekai_alert.py`），确认 `query_render.py` 逐字节一致，其余差异均为合理的私密/公开边界隔离（Ayaya 预测源、明信片私有路径与 `mitm-server` 仅保留在 `pjsek-tracker`），无漏同步的逻辑修复。
- **变更**：
  1. [src/card_render.py](src/card_render.py)：补齐 Arch/Fedora/Alpine 系 Linux 常见路径 `/usr/share/fonts/noto-cjk/NotoSansCJK-{Regular,Bold}.ttc`，与 `pjsek-tracker` 对齐。
  2. [tests/test_sekai_query.py](tests/test_sekai_query.py)：新增 `test_public_repo_desensitization_guard`，自动扫描 `src/*.py`、`example_config/*.json` 与 `README.md`，防止私服地址、服务器路径与私有预测源误同步进公开仓。
- **本次实测**：本地全量 `unittest` **32/32 通过**（`pjsek-tracker` 同期 **179/179 通过**）；未修改生产机，未推送 GitHub。

## 2026-12-23 国服称号文案还原、仿游戏徽章、编成真卡面与奖励图标（已推送 GitHub）

- **变更**：更新 [src/sekai_query.py](src/sekai_query.py)、[src/sekai_query_p2.py](src/sekai_query_p2.py)、[src/query_render.py](src/query_render.py)、[src/query_render_p2.py](src/query_render_p2.py)、[tests/test_sekai_query_p2.py](tests/test_sekai_query_p2.py) 及 [README.md](README.md)：
  1. 修复国服 `honors.json` 逐级文案折叠（`honorMissions` + `compactResourceBoxDetails`），补齐 `limitevent`/`limitevent_v2`/`sekai_echo` 中文分类及逐级稀有度/资源解析、FC/AP 曲数角标。
  2. 新增游戏原生圆润胶囊称号与羁绊徽章渲染（`render_honor_badge`：官方 26 角色主题色 + `160×136` SD 角色立绘 + `380×80` 官方字牌 + 5 角星等级标志 + 胶囊金属/彩虹边框），升级 `/称号` 列表卡与 `/个人信息`「佩戴称号」栏。
  3. `/个人信息`「当前编成」接入 `118×118` 真实卡面缩略图（尊重 `defaultImage` 花前/花后，含星级与 `破N` 角标及离线头像兜底），修复 `KAITO`/`MEIKO` 短名截断，同步 `/打歌奖励` 可选本地图标加载（`reward_icon_dir` / `_load_reward_icon`）。
- **边界与脱敏**：不含私有预测源，已通过零泄漏扫描；称号渲染为纯 Python/Pillow 独立实现，零 AGPL 代码复制。
- **未验证**：未连接真实 QQ 通道收发图片。

## 2026-12-23 同步新增 `/打歌奖励` 剩余成就奖励总览卡

- **变更**：同步 [src/sekai_query_p2.py](src/sekai_query_p2.py)（`handle_music_rewards()` 与 CN 6.4.0 `compactUserMusicAchievements` / 旧版 `userMusicAchievements` 双格式支持）、[src/query_render_p2.py](src/query_render_p2.py)（`render_music_rewards_card()` 1080px 4 KPI + 3×2 难度网格图卡）、[src/sekai_query.py](src/sekai_query.py)（路由与帮助文本）及 [README.md](README.md)，并在 [tests/test_sekai_query_p2.py](tests/test_sekai_query_p2.py) 补充精确扣减断言。
- **本次实测**：本地全量 `unittest` **29/29 通过**（`2.174s`）。
- **2026-12-23 溢出修复**：同步 [src/query_render_p2.py](src/query_render_p2.py) 固定 `FC` 进度胶囊边界与自适应字号，防止三位数 `FC`（如 `189/196`、`218/226`）向右溢出面板边框；本地 `29/29` 通过（`2.645s`）。

## 2026-12-23 同步 `/查箱` 花前+花后卡面缩略图与磁盘缓存

- **变更**：同步 [src/query_render.py](src/query_render.py)、[src/query_render_p2.py](src/query_render_p2.py)、[src/sekai_query.py](src/sekai_query.py)、[src/sekai_query_p2.py](src/sekai_query_p2.py)（支持 CN→JP 双镜像回退、并发预取、`thumbs/` 原子磁盘缓存，以及 `/查箱` 并排 `78×78` 花前+花后缩略图与未持有柔和灰度效果；`/查卡` 同步接入高清卡面），并在 [tests/test_sekai_query_p2.py](tests/test_sekai_query_p2.py) 新增双缩略图与 URL 辅助单测。
- **本次实测**：本地全量 `unittest` **29/29 通过**（`3.416s`）。

## 2026-12-23 同步适配国服 6.4.0 紧凑列式打歌成绩 `compactUserMusicResults`

- **变更**：同步 [src/sekai_query.py](src/sekai_query.py) 新增 `_iter_music_results()` 解析 `compactUserMusicResults`（兼容 `__ENUM__` / `enums`），恢复 `个人信息` 各难度打歌统计、`进度` 与 `b30`；在 [tests/test_sekai_query.py](tests/test_sekai_query.py) 新增 `test_compact_user_music_results_support`。
- **本次实测**：本地全量 `unittest` **28/28 通过**（`2.109s`）。

## 2026-12-23 同步修复局部国服快照缺少 `userGamedata` 导致空图

- **变更**：同步 [src/sekai_query.py](src/sekai_query.py) 的 `load_cn_suite()` 完整性校验（缺少或空 `userGamedata` 时直接提示「当前同步到的个人数据不完整」，不再渲染全 `0` 空图）；在 [tests/test_sekai_query.py](tests/test_sekai_query.py) 新增 `test_partial_suite_rejected_cleanly`。
- **本次实测**：本地全量 `unittest` **27/27 通过**（`3.167s`）。
- **待跟进（本轮未改）**：CN 6.4.0 紧凑打歌记录字段 `compactUserMusicResults` 尚未适配。

## 2026-12-23 修复 CI #10 可选依赖导入失败（`msgpack`/`AES`）

- **原因**：`tests/test_sekai_query.py` 在模块顶层无条件导入可选依赖 `msgpack` 与 `cryptography`，而 `requirements.txt` 仅安装 `Pillow`、`requests`、`websocket-client`，导致 GitHub Actions CI #10（`51250837018`）报错 `ModuleNotFoundError: No module named 'msgpack'`。
- **修复**：在 [tests/test_sekai_query.py](tests/test_sekai_query.py) 中对 `msgpack` 与 AES 后端（兼容 `cryptography` / `pycryptodome`）改为可选导入守卫，移除未使用的 `query_render` 导入，将加密 MessagePack 往返测试拆为独立 `@unittest.skipUnless` 用例，并新增纯标准库包装 JSON 快照测试。
- **本次实测**：本地全量 `unittest` **26/26 通过**（`1.989s`）；模拟无 `msgpack`/`cryptography`/`Crypto` 的最小 CI 环境 **25 通过 + 1 跳过**（`2.020s`）。

## 2026-12-23 同步国服（CN）个人查询模块 Phase 2（已移除谱面预览、时速/日速及线性预测兜底，脱敏版，已推送 GitHub）

- **变更**：同步新增 [src/query_render_p2.py](src/query_render_p2.py)（8 类 1080px 纯 Pillow 图卡，含 `render_border_predict_card`，已修 `MEIKO`/`KAITO` 短名截尾）、[src/sekai_query_p2.py](src/sekai_query_p2.py)（查箱/称号/仅采信上游的结活预测/5 项本地养成；按用户需求已移除 `谱面预览`、`query_chart_dir`、`BorderHistoryStore`、`时速`/`日速`、`query_border_history_path` 与线性外推兜底）、更新 [src/sekai_query.py](src/sekai_query.py)（同步调整 `DEFAULT_MASTER_URLS` 为 `cdn.jsdelivr.net` → `fastly.jsdelivr.net` → `raw.githubusercontent.com`）、[example_config/config.example.json](example_config/config.example.json)、[README.md](README.md) 及新增 [tests/test_sekai_query_p2.py](tests/test_sekai_query_p2.py)（同步更新 [tests/test_sekai_query.py](tests/test_sekai_query.py) 移除旧配置项）。
- **本次实测**：`python -m py_compile` 通过；全量 `python -m unittest discover -s tests -q` **25/25 通过**（`3.624s`）；脱敏扫描覆盖全部 `src/*.py` 与 `example_config/*.json`，零私有 IP、私有目录或私密配置文件名；历史残留扫描确认无 `BorderHistoryStore`/`border_history`/`border_hourly`/`border_daily`/`handle_border_speed`/`render_border_speed_card`/`extrapolate_prediction`/`query_border_history_path` 残留（仅保留单测负向断言）。
- **未验证**：未连接真实 QQ 通道收发图片，未在生产环境联调真实国服快照与外网榜线源。

## 2026-12-23 同步国服（CN）个人查询模块 Phase 1（脱敏版，仅本地验收）

- **变更**：同步 `pjsek-tracker` 新增的国服 Phase 1 轻量查询能力，保持零私有 IP、零凭据/Token、零私有路径脱敏约束：
  1. 新增 [src/query_render.py](src/query_render.py)（1080px 纯 Pillow 6 类图卡渲染器，复用 `src/card_render.py` 有界缓存，修复叠加进度条 `bg=None` 绘制问题）与 [src/sekai_query.py](src/sekai_query.py)（7 组高频指令、别名筛选、主数据懒加载、多格式个人快照读取与 TTL 榜线客户端，注明 `Team-Haruki` MIT 来源署名）。
  2. 接入 [src/qqbot.py](src/qqbot.py)（`handle_event` 隔离路由 + `_send_query_reply` 图片发送与文字兜底，不干扰 `状态` 与 `烤森监听`）。
  3. 更新 [example_config/config.example.json](example_config/config.example.json) 与 [README.md](README.md) 补齐查询配置项与模块说明；新增 [tests/test_sekai_query.py](tests/test_sekai_query.py)（含自动脱敏扫描测试）。
- **本次实测**：`python -m py_compile` 通过；全量 `python -m unittest discover -s tests -q` **23/23 通过**（`1.600s`）；脱敏扫描确认 `src/*.py` 与 `example_config/*.json` 无私有 IP、私有目录或私密配置文件名。
- **未验证**：未连接真实 QQ 开放平台通道收发图片，未在生产环境验证真实国服快照与外网榜线源，未提交推送 GitHub。

## 2026-12-17 绘图缓存与并发回归

- **变更**：绘图缓存按最近使用顺序淘汰。遮罩 128 项 / 16 MiB、阴影 64 项 / 24 MiB、头像 128 项 / 20 MiB、属性图标 64 项 / 4 MiB，字体 64 项、目录 32 项。文件更新按路径及头像尺寸替换旧版本，超大图仅供当次绘制。计数和淘汰加锁，命中、未命中及淘汰可在缓存对象查看。合并 6 条依赖分支，使用 Pillow 13.0.0、requests 2.34.2、websocket-client 1.9.2 的隔离环境验证。后续 Actions 升级分组。
- **本次实测**：Ruff 致命错误检查通过，Python 3.13 全量 unittest 20/20。新增最近使用顺序、容量、超大图、同文件 1000 次变更及 4 线程读写测试。对比 Git 9421fb1 与本次源码，交替 5 轮，每轮绘制 10 张同样卡片，中位 393.46 → 394.48 ms，输出 PNG 字节完全相同。预热后生成 1000 种遮罩，保留条目 1001 → 98，按 L 模式像素估算 168.98 → 15.85 MiB（降 90.6%）。测试时另有视频压力任务，耗时只供观察，内存数字不含进程其他对象。
- **历史验证**：此前已复用头像、字体、遮罩和阴影，本轮在旧版基础上加容量限制。
- **未验证**：未部署，未连接实际推送渠道，未测服务器长期驻留内存。未打包发版。
