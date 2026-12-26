#!/usr/bin/env bash
# KikuSub 四层校验入口（L0–L3）。一条命令代替「凭记忆挑测试」。
#
#   bash tools/check/tier.sh l0                  # 静态守卫，7 项并行，墙钟约 5–6 秒
#   bash tools/check/tier.sh l0 --fast           # 纯静态子集（无 svelte-check / smoke），约 3 秒
#   bash tools/check/tier.sh l1                  # 按 git diff 自动选域（对比 main 的分叉点）
#   bash tools/check/tier.sh l1 --domain server  # 按域跑（core / server / cli / guard / desktop-main / renderer / docs）
#   bash tools/check/tier.sh l1 --files core/ai_proposal.py server/routes_ai.py
#   bash tools/check/tier.sh l2                  # 合并前全量门禁（与 CI 对齐，含 check:svelte）
#   bash tools/check/tier.sh l3 --shots          # 发版前：构建 + 截图矩阵 PSNR 对比
#   bash tools/check/tier.sh l3 --pack           # 发版前：重打 sidecar/CLI 并装配 .app（不打开）
#   bash tools/check/tier.sh l3 --preflight      # 发版前：preflight.sh --with-tests
#   bash tools/check/tier.sh l3 --eval           # 只打印真实模型评测命令（需权重，不自动跑）
#
#   任一层都可加 --json（人类输出走 stderr，JSON 走 stdout）。
#
# 分层依据与实测耗时见 AGENTS.md §5「验证时机」与 docs/contracts/engineering-practice.md。
# 映射规则在 tools/check/map.tsv；域清单由 tools/check/test_groups.py 现算（新增测试文件自动纳入）。
#
# 无窗口铁律（AGENTS.md §0.5）：本脚本从不设置 KIKUSUB_ALLOW_WINDOW，也不调用 npm start、
# 裸 npx electron、rebuild.sh --open。截图一律走 capture_matrix.sh（透明窗口 + --screenshot）。
#
# 退出码：0 全绿；1 有失败项；2 用法错误 / 环境缺件。
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

now() { perl -MTime::HiRes=time -e 'printf "%.3f\n", time'; }
elapsed() { "$PY" -c "print('%.1f' % (float('$2') - float('$1')))"; }
say() { printf '%s\n' "$*"; }
hr() { printf '%s\n' "------------------------------------------------------------"; }

# --json：人类输出转 stderr，JSON 最后写回原 stdout（fd 3）
JSON=0
ARGS=()
for a in "$@"; do
  if [ "$a" = "--json" ]; then JSON=1; else ARGS+=("$a"); fi
done
if [ "$JSON" = "1" ]; then exec 3>&1 1>&2; fi

# ---------------------------------------------------------------- 环境
# 临时目录钉在仓库内：Agent 沙箱里 /private/var/folders 下的 mkdir 会被代理拦掉，
# 表现为 tmp_path 用例整片 FileExistsError（假红）。
export TMPDIR="${KIKUSUB_TIER_TMPDIR:-$REPO_ROOT/build/tmp}"
export KIKUSUB_ASSET_SNAPSHOTS_DIR="${KIKUSUB_ASSET_SNAPSHOTS_DIR:-$TMPDIR/asset_snapshots}"
mkdir -p "$TMPDIR" 2>/dev/null || true
# 过期 pytest 临时目录（>24h）会自动堆积到几百 MB；每次入口顺手清掉。
find "$TMPDIR" -mindepth 1 -maxdepth 1 -type d -name 'pytest-of-*' -mmin +1440 \
  -exec rm -rf -- {} + 2>/dev/null || true

# 同理：Agent 环境会注入 sitecustomize shim（PYTHONPATH），它同样会拦 mkdir。
case "${PYTHONPATH:-}" in
  *sandbox-center-runtime-kit*) unset PYTHONPATH ;;
esac

# 沙箱 / CI 里 Chromium 初始化不了（SIGTRAP 秒退、无 PNG），补启动参数。
# 只在没显式指定、且确实是受限环境时注入；本机正常跑不注入，避免影响像素对比。
if [ -z "${KIKUSUB_SHOT_ELECTRON_ARGS:-}" ]; then
  if [ -n "${SANDBOX_CENTER_IPC_ADDRESS:-}" ] || [ -n "${CI:-}" ]; then
    export KIKUSUB_SHOT_ELECTRON_ARGS="--no-sandbox --disable-gpu"
  fi
fi

PY=""
for cand in "$REPO_ROOT/.venv/bin/python" "$REPO_ROOT/../.venv/bin/python"; do
  if [ -x "${cand}" ]; then PY="${cand}"; break; fi
done
if [ -z "$PY" ]; then PY="$(command -v python3 || true)"; fi
[ -n "$PY" ] || { echo "找不到 python" >&2; exit 2; }

TMP="$(mktemp -d -t kikusub-tier)"
trap 'rm -rf "$TMP" 2>/dev/null || true' EXIT

# 全量并行（实测 224s → 40s，`-n auto --dist loadfile`：同一文件的用例锁在同一 worker，
# 避免 26 个起子进程的用例跨 worker 抢资源）。
# 只给 L2 用——L1 是定向跑（2–40s），多进程启动开销会盖过收益。
# 没装 pytest-xdist 就退回串行：缺一个可选依赖不该让门禁变红。
# 数组在 bash 3.2 + `set -u` 下展开要写成 ${A[@]+"${A[@]}"}，否则空数组会报 unbound。
PYTEST_JOBS=()
if "$PY" -c "import xdist" 2>/dev/null; then
  PYTEST_JOBS=(-n "${KIKUSUB_PYTEST_WORKERS:-auto}" --dist loadfile)
fi

RESULTS="$TMP/results.tsv"   # name \t ok \t seconds
: > "$RESULTS"
record() { printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$RESULTS"; }

json_out() {
  "$PY" - "$RESULTS" "$1" <<'PY'
import json, sys
rows = [l.split("\t") for l in open(sys.argv[1], encoding="utf-8").read().splitlines() if l.strip()]
items = [{"name": n, "ok": ok == "1", "seconds": float(s)} for n, ok, s in rows]
print(json.dumps({"tier": sys.argv[2], "ok": all(i["ok"] for i in items),
                  "total_seconds": round(sum(i["seconds"] for i in items), 2),
                  "items": items}, ensure_ascii=False, indent=2))
PY
}

# ---------------------------------------------------------------- L0
# ruff 跟着解析出来的解释器走：干净 shell（PATH 里没有 venv）裸调 `ruff` 会
# `command not found`，而 `$PY` 旁边的 ruff 一直都在。找不到再退回 PATH。
item_ruff()     { local r; r="$(dirname "$PY")/ruff"; [ -x "$r" ] || r="$(command -v ruff)"; "$r" check . ; }
item_compile()  { "$PY" -m compileall -q core server tools tests ; }
item_tsc()      { ( cd desktop && npm run check ) ; }
item_guards()   { "$PY" -m pytest -q tests/test_big_file_budget.py tests/test_no_window_policy.py \
                    tests/test_no_zoom200_policy.py tests/test_ui_label_hygiene.py ; }
# docs + boundary 合一个进程：两者都要 import torch，并行跑会互相抢 CPU，
# 实测 8 项全并行时墙钟被拖到 9.8s，合并后回到 6s 量级（单进程共享一次 import）。
item_guards2()  { "$PY" -m pytest -q tests/test_docs_health.py tests/test_core_boundary.py \
                    tests/test_import_graph.py tests/test_no_bare_binaries.py ; }
item_smoke()    { "$PY" -m core.smoke ; }
item_svelte()   { ( cd desktop && npm run check:svelte ) ; }

# 生成类型漂移（G4）：api.gen.ts 与 OpenAPI 逐字节比对，约 1.7s（要装配一次 FastAPI）。
item_types()    { "$PY" -m pytest -q tests/test_api_types_fresh.py ; }

# 渲染层单向依赖（G2）：只跑那一个文件，600ms 量级，不拉整个 test:main。
item_layering() { ( cd desktop && node --test test/layering.test.mjs ) ; }

# 名称 → 中文说明（失败时打出来，免得回头翻脚本）
label() {
  case "$1" in
    ruff)     echo "ruff 全仓 Lint" ;;
    compile)  echo "语法编译（core server tools tests）" ;;
    tsc)      echo "tsc --noEmit（TS 类型）" ;;
    guards)   echo "静态守卫 4 件（大文件预算 / 无窗口 / 禁缩放 / 标签卫生）" ;;
    guards2)  echo "文档健康 + 内核边界 + Python 依赖图 + 外部命令/引擎分派（P1–P7、B1–B3）" ;;
    smoke)    echo "core.smoke（内核 import 冒烟）" ;;
    svelte)   echo "svelte-check 基线（.svelte 唯一类型防线）" ;;
    layering) echo "渲染层单向依赖（lib 不 import views、无环、不直写 exporter）" ;;
    types)    echo "生成类型漂移（api.gen.ts == OpenAPI）" ;;
    *)        echo "$1" ;;
  esac
}

l0() {
  local fast=0
  [ "${1:-}" = "--fast" ] && fast=1
  local names="ruff compile tsc guards"
  [ "$fast" = "0" ] && names="ruff compile tsc guards guards2 smoke svelte layering types"

  say "== L0 静态守卫（$( [ "$fast" = 1 ] && echo "fast：4 项" || echo "全量：9 项" )，并行）=="
  local t0; t0="$(now)"
  local n
  for n in $names; do
    eval "start_$n=\$(now)"
    ( "item_$n" ) > "$TMP/$n.log" 2>&1 &
    eval "pid_$n=\$!"
  done

  local fail=0 d ok
  for n in $names; do
    local vpid="pid_$n" vstart="start_$n"
    if wait "${!vpid}"; then ok=1; else ok=0; fi
    d="$(elapsed "${!vstart}" "$(now)")"
    record "$n" "$ok" "$d"
    if [ "$ok" = "1" ]; then
      printf '  ✅ %-9s %5ss  %s\n' "$n" "$d" "$(label "$n")"
    else
      fail=$((fail + 1))
      printf '  ❌ %-9s %5ss  %s\n' "$n" "$d" "$(label "$n")"
      sed -n '1,12p' "$TMP/$n.log" | sed 's/^/       | /'
    fi
  done

  hr
  say "L0 墙钟：$(elapsed "$t0" "$(now)")s（并行；串行约 17s）"
  [ "$fail" -eq 0 ] || { say "❌ L0 有 $fail 项失败"; return 1; }
  say "✅ L0 通过"
  return 0
}

# ---------------------------------------------------------------- L1
# 规则：map.tsv 里 pattern<TAB>kind<TAB>payload；最长匹配优先。
# kind: pytest（直接列测试文件）| group（按域现算）| npm（desktop 下 npm run <script>）
#       | self（改的就是测试本身，直接跑该文件）| none（只提示）
resolve_rule() {
  local file="$1" best_len=0 best_kind="" best_payload=""
  while IFS=$'\t' read -r pat kind payload; do
    case "$pat" in ''|\#*) continue ;; esac
    case "$file" in
      $pat)
        if [ "${#pat}" -gt "$best_len" ]; then
          best_len="${#pat}"; best_kind="$kind"; best_payload="$payload"
        fi
        ;;
    esac
  done < tools/check/map.tsv
  [ -n "$best_kind" ] && printf '%s\t%s\n' "$best_kind" "$best_payload"
}

domain_files() {
  local cache="$TMP/domain-$1.txt"
  if [ ! -s "$cache" ]; then
    "$PY" tools/check/test_groups.py "$1" > "$cache"
  fi
  cat "$cache"
}

l1() {
  local domain="" files="" base="main" last_failed=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --domain) domain="${2:?}"; shift 2 ;;
      --files)  shift; while [ $# -gt 0 ] && [ "${1#--}" = "$1" ]; do files="$files $1"; shift; done ;;
      --base)   base="${2:?}"; shift 2 ;;
      --lf)     last_failed=1; shift ;;
      *) echo "l1 未知参数：$1" >&2; return 2 ;;
    esac
  done

  local pt="$TMP/pytest.txt" np="$TMP/npm.txt" hints="$TMP/hints.txt" changed="$TMP/changed.txt"
  : > "$pt"; : > "$np"; : > "$hints"; : > "$changed"

  if [ -n "$domain" ]; then
    case "$domain" in
      core|server|cli|guard) domain_files "$domain" | tr ' ' '\n' | sed '/^$/d' >> "$pt" ;;
      docs)            echo "tests/test_docs_health.py" >> "$pt" ;;
      desktop-main)    echo "test:main" >> "$np" ;;
      renderer)        printf 'check\ncheck:svelte\n' >> "$np" ;;
      *) echo "未知域：${domain}（core / server / cli / guard / desktop-main / renderer / docs）" >&2; return 2 ;;
    esac
    echo "（--domain ${domain}）" >> "$changed"
  else
    if [ -n "$files" ]; then
      printf '%s\n' $files > "$changed"
    else
      local mb
      mb="$(git merge-base HEAD "$base" 2>/dev/null || true)"
      { [ -n "$mb" ] && git -c core.quotepath=false diff --name-only "$mb" -- . ;
        git -c core.quotepath=false diff --name-only ;
        git -c core.quotepath=false ls-files --others --exclude-standard ; } \
        | sed '/^$/d' | sort -u > "$changed"
    fi

    local f rule kind payload
    while read -r f; do
      [ -n "$f" ] || continue
      rule="$(resolve_rule "$f")"
      kind="${rule%%	*}"; payload="${rule#*	}"
      case "$kind" in
        pytest) printf '%s\n' $payload >> "$pt" ;;
        group)  domain_files "$payload" | tr ' ' '\n' | sed '/^$/d' >> "$pt" ;;
        npm)    printf '%s\n' $payload >> "$np" ;;
        self)   printf '%s\n' "$f" >> "$pt" ;;
        none)   printf '%s\t%s\n' "$f" "$payload" >> "$hints" ;;
        *)      printf '%s\t%s\n' "$f" "未映射：按域回退" >> "$hints"
                case "$f" in
                  core/*)   domain_files core | tr ' ' '\n' | sed '/^$/d' >> "$pt" ;;
                  server/*) domain_files server | tr ' ' '\n' | sed '/^$/d' >> "$pt" ;;
                  tools/kikusub/*) domain_files cli | tr ' ' '\n' | sed '/^$/d' >> "$pt" ;;
                  desktop/*) printf 'check\ncheck:svelte\n' >> "$np" ;;
                esac
                ;;
      esac
    done < "$changed"
  fi

  local n_changed; n_changed="$(wc -l < "$changed" | tr -d ' ')"
  if [ "$n_changed" = "0" ]; then
    say "== L1 == 没有改动文件（对比 ${base} 的分叉点与工作区），无需跑。"
    return 0
  fi

  local targets="" scripts=""
  if [ -s "$pt" ]; then targets="$(sort -u "$pt" | tr '\n' ' ' | sed 's/ *$//')"; fi
  if [ -s "$np" ]; then scripts="$(sort -u "$np" | tr '\n' ' ' | sed 's/ *$//')"; fi

  say "== L1（按改动域定向）=="
  say "改动文件（${n_changed}）："
  sed 's/^/  · /' "$changed"
  [ -s "$hints" ] && { say "提示："; sed 's/^/  ! /' "$hints"; }
  say "选中目标："
  if [ -n "$targets" ]; then say "  pytest $(printf '%s' "$targets" | wc -w | tr -d ' ') 个文件"; fi
  if [ -n "$scripts" ]; then say "  npm run $(printf '%s' "$scripts" | sed 's/ / + npm run /g')"; fi
  if [ -z "$targets" ] && [ -z "$scripts" ]; then
    say "  （无可跑目标，只提示；涉及截图/打包的改动请走 l3）"
    return 0
  fi

  local n_t=0
  [ -n "$targets" ] && n_t="$(printf '%s' "$targets" | wc -w | tr -d ' ')"
  if [ "$n_t" -gt 25 ]; then
    say "⚠️  选中 ${n_t} 个测试文件，预计超过 1 分钟——跨域改动建议直接 l2。"
  fi
  local n_server; n_server="$(domain_files server | wc -w | tr -d ' ')"
  if [ "$n_t" -ge "$n_server" ]; then
    say "⚠️  命中 server 全域（${n_server} 个文件，实测约 171s）：确认是跨路由改动，否则请用 --files 缩小。"
  fi

  local fail=0 t0 t1 s
  local fail_log="$REPO_ROOT/build/tmp/tier-last-fail.log"
  if [ -n "$targets" ] || [ "$last_failed" = "1" ]; then
    t0="$(now)"
    local run_log="$TMP/pytest-run.log"
    local jobs=()
    if [ "$last_failed" = "1" ]; then
      jobs=("--lf")
    else
      local n_t0; n_t0="$(printf '%s' "$targets" | wc -w | tr -d ' ')"
      # 定向跑文件少时单进程更快；>=8 个文件才值得付 xdist 启动成本。
      if [ "$n_t0" -ge 8 ] && [ "${#PYTEST_JOBS[@]}" -gt 0 ]; then
        jobs=(${PYTEST_JOBS[@]+"${PYTEST_JOBS[@]}"})
      fi
    fi
    if "$PY" -m pytest -q ${jobs[@]+"${jobs[@]}"} $targets > "$run_log" 2>&1; then
      t1="$(now)"; record "pytest" 1 "$(elapsed "$t0" "$t1")"
      say "✅ pytest 通过（$(elapsed "$t0" "$t1")s）"
    else
      t1="$(now)"; record "pytest" 0 "$(elapsed "$t0" "$t1")"; fail=$((fail + 1))
      mkdir -p "$(dirname "$fail_log")" 2>/dev/null || true
      cp "$run_log" "$fail_log" 2>/dev/null || true
      say "❌ pytest 失败（完整输出：build/tmp/tier-last-fail.log）"
      sed -n '/^FAILED /p' "$run_log" | sed 's/^/  /'
      say "↻ 快速复跑：../.venv/bin/python -m pytest --lf -x --tb=short"
      say "  （或：bash tools/check/tier.sh l1 --lf）"
    fi
  fi
  for s in $scripts; do
    t0="$(now)"
    if ( cd desktop && npm run "$s" ); then
      t1="$(now)"; record "npm:$s" 1 "$(elapsed "$t0" "$t1")"
      say "✅ npm run ${s}（$(elapsed "$t0" "$t1")s）"
    else
      t1="$(now)"; record "npm:$s" 0 "$(elapsed "$t0" "$t1")"; fail=$((fail + 1))
      say "❌ npm run $s"
    fi
  done

  hr
  [ "$fail" -eq 0 ] || { say "❌ L1 有 $fail 项失败"; return 1; }
  say "✅ L1 通过"
  return 0
}

# ---------------------------------------------------------------- L2
l2() {
  local fail=0 t0 t1
  l0 || fail=$((fail + 1))

  say ""; say "== L2 全量门禁（合并前；与 CI 对齐）=="

  t0="$(now)"
  if "$PY" -m pytest -q ${PYTEST_JOBS[@]+"${PYTEST_JOBS[@]}"}; then
    t1="$(now)"; record "pytest-full" 1 "$(elapsed "$t0" "$t1")"
    say "✅ pytest 全量（$(elapsed "$t0" "$t1")s）"
  else
    t1="$(now)"; record "pytest-full" 0 "$(elapsed "$t0" "$t1")"; fail=$((fail + 1)); say "❌ pytest 全量"
  fi

  t0="$(now)"
  if ( cd desktop && npm run build ); then
    t1="$(now)"; record "vite-build" 1 "$(elapsed "$t0" "$t1")"
    say "✅ vite build（$(elapsed "$t0" "$t1")s）"
  else
    t1="$(now)"; record "vite-build" 0 "$(elapsed "$t0" "$t1")"; fail=$((fail + 1)); say "❌ vite build"
  fi

  t0="$(now)"
  if ( cd desktop && npm run test:main ); then
    t1="$(now)"; record "test:main" 1 "$(elapsed "$t0" "$t1")"
    say "✅ 主进程用例（$(elapsed "$t0" "$t1")s）"
  else
    t1="$(now)"; record "test:main" 0 "$(elapsed "$t0" "$t1")"; fail=$((fail + 1)); say "❌ 主进程用例"
  fi

  # preflight 是**发版**闸门，不是合并闸门：sidecar 新鲜度这类项在开发分支上本来就会红。
  # 所以这里只提示不判红（CI 也不跑它）；发版前用 l3 --preflight，那里必须为 0。
  t0="$(now)"
  if bash tools/release/preflight.sh --no-fast-tests; then
    t1="$(now)"; record "preflight" 1 "$(elapsed "$t0" "$t1")"
    say "✅ preflight 静态段（$(elapsed "$t0" "$t1")s）"
  else
    t1="$(now)"; record "preflight" 1 "$(elapsed "$t0" "$t1")"
    say "⚠️  preflight 有阻塞项（发版才必须为 0；不影响本次合并判定）"
  fi

  hr
  [ "$fail" -eq 0 ] || { say "❌ L2 有 $fail 项失败"; return 1; }
  say "✅ L2 通过"
  return 0
}

# ---------------------------------------------------------------- L3
l3() {
  local do_shots=0 do_pack=0 do_pre=0 do_eval=0 any=0 a
  for a in "$@"; do
    case "$a" in
      --shots) do_shots=1; any=1 ;;
      --pack) do_pack=1; any=1 ;;
      --preflight) do_pre=1; any=1 ;;
      --eval) do_eval=1; any=1 ;;
      --all) do_shots=1; do_pack=1; do_pre=1; do_eval=1; any=1 ;;
      *) echo "l3 未知参数：$a" >&2; return 2 ;;
    esac
  done

  say "== L3 发版前真实环境验收 =="
  if [ "$any" = "0" ]; then
    say "什么都没指定。可选项（可组合）："
    say "  --shots      构建渲染层 + 截图矩阵 PSNR 对比（约 82s）"
    say "  --pack       重打 sidecar/CLI 并装配 .app（不打开，约 4–6 分钟）"
    say "  --preflight  preflight.sh --with-tests（约 226s）"
    say "  --eval       打印真实模型评测命令（需权重，不自动跑）"
    return 0
  fi

  local fail=0 t0 t1

  if [ "$do_shots" = "1" ]; then
    t0="$(now)"
    # capture_matrix.sh 自己不构建：不先 build 就会截到旧 dist（假绿）。
    if ( cd desktop && npm run build ) && \
       bash tools/shots/capture_matrix.sh --compare docs/images/shots/baseline; then
      t1="$(now)"; record "shots" 1 "$(elapsed "$t0" "$t1")"
      say "✅ 截图矩阵（$(elapsed "$t0" "$t1")s）"
    else
      t1="$(now)"; record "shots" 0 "$(elapsed "$t0" "$t1")"; fail=$((fail + 1))
      say "❌ 截图矩阵（看 /tmp/kikusub-shot-*.log）"
    fi
  fi

  if [ "$do_pack" = "1" ]; then
    t0="$(now)"
    # 默认不打开；这里绝不传 --open。
    if bash tools/pack/rebuild.sh; then
      t1="$(now)"; record "pack" 1 "$(elapsed "$t0" "$t1")"
      say "✅ 装配完成（$(elapsed "$t0" "$t1")s，未打开）"
    else
      t1="$(now)"; record "pack" 0 "$(elapsed "$t0" "$t1")"; fail=$((fail + 1)); say "❌ 装配失败"
    fi
  fi

  if [ "$do_pre" = "1" ]; then
    t0="$(now)"
    if bash tools/release/preflight.sh --with-tests; then
      t1="$(now)"; record "preflight-tests" 1 "$(elapsed "$t0" "$t1")"
      say "✅ preflight --with-tests（$(elapsed "$t0" "$t1")s）"
    else
      t1="$(now)"; record "preflight-tests" 0 "$(elapsed "$t0" "$t1")"; fail=$((fail + 1)); say "❌ preflight 有阻塞项"
    fi
  fi

  if [ "$do_eval" = "1" ]; then
    say ""
    say "评测台（需模型权重，脚本不代跑；改断句/VAD/引擎后必须跑同一区间）："
    say "  $PY tools/eval/run_clip.py --engine whisper \\"
    say "      --media <片源> --ref <参考.srt> --from 0 --to 300 --fixtures <素材目录> \\"
    say "      --baseline tools/eval/baseline.json"
    say "  $PY tools/eval/score_srt.py --reference <参考.srt> --hypothesis <产出.srt> --from 0 --to 300"
    say "  详见 tools/eval/README.md"
  fi

  hr
  [ "$fail" -eq 0 ] || { say "❌ L3 有 $fail 项失败"; return 1; }
  say "✅ L3 指定项通过"
  return 0
}

# ---------------------------------------------------------------- 入口
cmd="${ARGS[0]:-}"
set -- "${ARGS[@]:1}"
case "$cmd" in
  l0) l0 "$@" ;;
  l1) l1 "$@" ;;
  l2) l2 "$@" ;;
  l3) l3 "$@" ;;
  -h|--help|"") sed -n '2,28p' "$0"; exit 0 ;;
  *) echo "未知层级：${cmd}（l0 / l1 / l2 / l3）" >&2; exit 2 ;;
esac
rc=$?

if [ "$JSON" = "1" ]; then
  json_out "${cmd:-?}" >&3
fi
exit $rc
