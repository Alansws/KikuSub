# 校验分层契约（L0–L3）

> 2026-12-11（阶段 a）起，**「改完跑什么」不再靠记忆**：唯一入口是
> [`tools/check/tier.sh`](../../tools/check/tier.sh)，规则表在
> [`tools/check/map.tsv`](../../tools/check/map.tsv)，域划分由
> [`tools/check/test_groups.py`](../../tools/check/test_groups.py) 现算。
>
> 这份文档只回答三件事：每层是什么、跑多久、什么时候跑。**命令以脚本为准**，
> 这里写错会误导人，改动时请一并更新。

> **硬规则**：严禁 `tier.sh | grep | head`；失败日志 `build/tmp/tier-last-fail.log`，复跑用
> `pytest --lf -x --tb=short` 或 `tier.sh l1 --lf`；L1 ≥8 文件自动并行；git 用
> `-c core.quotepath=false`；每域 `test_groups.py` 只算一次；入口清旧 `build/tmp/pytest-of-*`。

## 1. 四层

| 层 | 命令 | 什么时候跑 | 覆盖 | 实测 |
| --- | --- | --- | --- | --- |
| **L0** | `tier.sh l0`（`--fast` 只跑前 4 项） | 改完即跑、commit 前 | ruff / 语法编译 / `tsc` / 静态守卫 4 件 / 文档健康+内核边界+**Python 依赖图** / `core.smoke` / `svelte-check` / **渲染层单向依赖** / **生成类型漂移** | 5–7s（9 项并行；串行 17s） |
| **L1** | `tier.sh l1`（`--domain`、`--files`、`--lf`） | 每次改动，按域定向 | 见 §2 映射：`core` 26s / `server` 按路由 10–30s / `cli` 40s / `desktop/main` 2s / `renderer` 7s / `docs` 2s；≥8 文件自动并行 | 2–40s |
| **L2** | `tier.sh l2` | 合入 `main` 前 | L0 + 全量 pytest（`-n auto --dist loadfile`）+ `vite build` + 主进程用例（与 CI 同口径）；preflight 静态段只提示不判红 | ≈56s（pytest 39s + L0 9s + build/主进程/preflight） |
| **L3** | `tier.sh l3 --shots/--pack/--preflight/--eval` | 发版前真实环境验收 | 截图矩阵 PSNR / sidecar+CLI+`.app` 装配 / `preflight.sh --with-tests` / 真实模型评测 | 82s / 2.3min（sidecar 要重打时）/ 55s / 数分钟起 |

耗时是 2026-12-11 在 arm64 本机量的（Python 3.12.2 venv、Node 22、pytest 9.2、14 核）。
机器不同会有出入，**数量级才是要记住的东西**。阶段 b（B-2）之后的改动见 §6。

2026-12-11 L0 由 7 项变 9 项（5.1–7.2s）：新增 `layering`（渲染层单向依赖，0.6s）与 `types`（`api.gen.ts` 与 OpenAPI 逐字节比对，1.7s），并把 Python 依赖图并进 `guards2`。规则见 `tests/test_import_graph.py`、`desktop/test/layering.test.mjs`、`tests/test_api_types_fresh.py`。

### 按改动范围对应

| 改动范围 | 每次改完 | 收尾 / 合入 `main` 前 |
| --- | --- | --- |
| **只是想看一眼界面**（任何改动） | `bash tools/dev/shot.sh /tmp/x.png`（2.3s，不出包） | — |
| 纯文档（`docs/`、`AGENTS.md`） | `tier.sh l0 --fast` + `tier.sh l1` | 同左 |
| `core/` 算法 | `tier.sh l0` + `tier.sh l1` | `tier.sh l2`；改断句/VAD 另跑 `score_srt.py` 同区间 |
| `server/` 路由 | `tier.sh l1` | `tier.sh l2` |
| `desktop/main/`（主进程） | `tier.sh l0` + `tier.sh l1` | `tier.sh l2` + 无窗口冒烟 `--screenshot` |
| `desktop/renderer/`（`.svelte` / `.ts`） | `tier.sh l0` + `tier.sh l1` | `tier.sh l2`；改交互再跑对应 `verify_*.mjs` |
| 样式、布局、主题 | 同上 | `tier.sh l3 --shots`（先 build 再 PSNR 对比） |
| 改了 Python 且**要装 `.app`** | — | `tier.sh l3 --pack`（默认不打开） |
| 发版 | — | `tier.sh l3 --preflight` + `tier.sh l3 --shots` |

## 2. 改动 → 测试的映射

`map.tsv` 三列：`pattern<TAB>kind<TAB>payload`，对仓库相对路径做 glob 匹配，**最长匹配优先**。

| kind | 含义 |
| --- | --- |
| `pytest` | payload 是测试文件列表（精确到模块，如 `core/ai_proposal.py` → 提案三件套） |
| `group` | payload 是域（`core` / `server` / `cli` / `guard`），由 `test_groups.py` 现算 |
| `npm` | payload 是 `desktop/` 下要跑的 script（如 `check check:svelte`） |
| `self` | 改的就是测试本身，直接跑该文件 |
| `none` | 单测覆盖不了（截图脚本、CI 配置），只打印「该走哪一层」 |

四个域的判据只有两条代码事实：测试模块是否 `import server`（→ `server`）、文件名是否命中
CLI 前缀（→ `cli`）；静态守卫单独成 `guard`；其余归 `core`。**新增测试文件自动进域**，
不需要登记——这正是手抄清单最容易烂掉的地方。

`tests/test_tier_contract.py` 守住三件事：映射不指向不存在的测试、域划分无遗漏无重叠、
入口脚本不绕开无窗口铁律。

## 3. 四处容易搞错的成本

1. **「看一眼界面」不是「出一个包」。** 看界面用 `bash tools/dev/shot.sh /tmp/x.png`：
   开发态启动（`main.cjs` 的 `pythonPath()` 在未打包时直连 `.venv/bin/python -m server`，
   改了 `core/` `server/` 重启即生效）、无窗口、实测 **2.3s**。出包用
   `tools/pack/rebuild.sh`：重打 sidecar 125s + 装配 70s ≈ **199s**。两者差 85 倍，
   把出包塞进每次改动是日常最大的浪费（阶段 b / B-2 实测）。
2. **纯 Python 改动不需要重打 sidecar。** 跑测试用 `.venv` 直跑；sidecar 只在
   「要装配 `.app` / 发版」时必须重打（实测 125s / 1.0 GB；`pytest.ini` 里记的 214s 是更冷的一次），
   `build_app.sh` 会拦旧的。
3. **`capture_matrix.sh` 自己不构建。** 改完源码不先 `npm run build` 就截图，截的是上一次的
   `renderer/dist`——得到的是假绿。`tier.sh l3 --shots` 已把顺序固定为「先 build 再对比」。
4. **`npm run shot` 内置全量 `vite build`。** 单屏取证每次多花 4s 重建；单屏用
   `tools/dev/shot.sh`（不构建，dist 过期会提醒），批量用 `capture_matrix.sh`
   （12 状态 77s，平均 6.4s/状态），不要一个个 `npm run shot`。
5. **取证全程静音（2026-12-12）。** 截图路径只读 DOM 状态（`paused` / `currentTime` /
   `seeking` / 帧数），出声与断言无关，而验证常常跑在用户戴着耳机的时候。主进程统一
   `appendSwitch('mute-audio')`（判定 `desktop/main/windowmode.cjs::shouldMuteShotAudio`），
   所有 `verify_*.mjs` 与截图矩阵一并生效，**不需要各脚本自己加参数**；想听声音设
   `KIKUSUB_KEEP_AUDIO=1`。只关输出，`video.muted` 仍是 false，不改任何 JS 可见状态。

## 4. 与 CI 的对齐

2026-12-11 对齐后，`.github/workflows/ci.yml` 与本层门禁的对应关系：

| CI 任务 | 对应层 | 备注 |
| --- | --- | --- |
| `lint`（ruff + compileall + presets 校验） | L0 | Python 统一 3.12；`compileall` 覆盖 `core server tools tests` |
| `test`（`core.smoke` + 全量 pytest） | L2 | 与 `tier.sh l2` 的 pytest 段同口径 |
| `desktop`（tsc + **svelte-check** + build + `test:main`） | L0 + L2 | 2026-12-11 补入 `check:svelte`（`tsc` 看不见 `.svelte`） |
| `release-tag` | L3 | tag 必须等于 `package.json` 版本、且提交在 `main` |

`preflight.sh` 是**发版**闸门，不进 CI，也不判 L2 的红：sidecar 新鲜度这类项在开发分支上
本来就会红（改过 Python 还没重打）。它只在 `tier.sh l3 --preflight` 里必须为 0。

**CI 仍然不覆盖**（有意为之，靠本地 L3）：60 个 `tools/shots/verify_*.mjs` 与截图矩阵
（需要 Electron）、sidecar / `.app` 装配、真实模型评测（需要权重）。这几项在发版前必须由
`tier.sh l3` 人工触发。

## 5. 已知的剩余成本（未在阶段 a 处理）

`server/` 域 158s 里约 55s 是 fixture 的 setup——`tests/test_server_*.py` 每条用例都
`create_app()` 重建一次 FastAPI，`tests/test_kikusub_cli.py` 每条都起一次 CLI 子进程。
改成模块级 fixture 预计能省一半以上，但那属于测试改造（会动 60+ 个文件的夹具），
需要单独工作包 + 行为锁定，不混在门禁分层里做。

## 6. 阶段 b（B-2）落地后的前后对比

2026-12-11 实测，同一台机器（arm64 14 核）。改动只优化「怎么跑」，不改变「跑什么」；
正式发版路径（`preflight.sh` / `l3 --pack` / `l3 --shots` / DMG）行为与产物不变。

| 场景 | 改造前 | 改造后 | 手段 |
| --- | --- | --- | --- |
| 改完看一眼界面 | 199s（`rebuild.sh`：sidecar 125s + 装配 70s） | **2.3s** | `tools/dev/shot.sh`：开发态直连 `.venv` sidecar，不出包 |
| `.app` 装配 | 70.2s | **12.9s**（热 11.7s） | sidecar/Electron/CLI 改 `cp -Rc`（clonefile，1.0 GB 从 55s → 1s）+ 图标按哈希缓存 + ffmpeg 先验签 + `build/pack` 排除 Spotlight |
| 其中 `lsregister` | 3.9s | 0（可关） | `KIKUSUB_LSREGISTER=0`（默认仍是 1） |
| 全量 pytest | 224s | **39s** | `-n auto --dist loadfile`（`tier.sh l2` / `preflight --with-tests` / CI 三处同步） |
| L2 整层 | 245s | **≈56s** | 上面两条 |
| `tsc --noEmit` | 1.1s | 0.67s | `incremental` + `tsBuildInfoFile`（缓存进 `node_modules/.cache/`） |

**刻意没做的**（查过、量过、收益不成立）：

- **不加「开发态浅签」开关**：`codesign --force --deep` 与只签主可执行文件实测都是 ~1s
  （子件本身已由 Electron / PyInstaller 自签，`--deep` 主要是重封资源树），省不到时间，
  却会让 `codesign --verify --strict` 变红。
- **不降 `capture_matrix.sh` 的 4500ms 延迟**：降到 1500ms 与基线的 PSNR 只有 40.5 dB，
  会让现有像素基线全部需要重拍，且把真正的回归淹没在噪声里。
- **不动 60 个 `verify_*.mjs` 的延迟**：它们各自已按页面调过（2500–7000ms），
  不是统一 5.5s；剩下的固定成本是每个脚本一次 Electron 冷启（~1.9s），要省只能做
  「单进程多状态截图」，那是 `main.cjs` 的新特性，风险高于收益。
- **不给 L1 加 `-n`**：定向跑 2–40s，多进程启动开销盖过收益。
