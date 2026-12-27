'use strict';

/**
 * 「一键配置 Agent 技能」的回归用例。
 *
 * 这里守的是：装完目录结构对、paths.json 带着正确的字幕目录、重复安装幂等、
 * 随包技能更新后能识别出"需要重新配置"。
 */

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

const { defaultTargetDir, install, listFiles, status } = require('../main/skill.cjs');

const SOURCE = path.join(__dirname, '..', 'resources', 'skill', 'kikusub-subtitle');

function tmpdir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-skill-'));
}

test('随包技能目录是完整的', () => {
  const files = listFiles(SOURCE);
  assert.ok(files.includes('SKILL.md'), '缺 SKILL.md');
  assert.ok(files.includes('references/cli-reference.md'), '缺 cli-reference.md');
  assert.ok(files.includes('references/digest.md'), '缺 digest.md');
  assert.ok(files.includes('references/asset-workflows.md'), '缺 asset-workflows.md');
  assert.ok(files.includes('references/sensitive-mode.md'), '缺 sensitive-mode.md');
  assert.ok(files.includes('references/parallel-chapters.md'), '缺 parallel-chapters.md');
  assert.ok(files.includes('references/text-triage-fallback.md'), '缺 text-triage-fallback.md');
  assert.ok(files.includes('references/proposal.schema.json'), '缺 schema');

  const skillDoc = fs.readFileSync(path.join(SOURCE, 'SKILL.md'), 'utf8');
  const sensitiveDoc = fs.readFileSync(path.join(SOURCE, 'references', 'sensitive-mode.md'), 'utf8');
  const parallelDoc = fs.readFileSync(path.join(SOURCE, 'references', 'parallel-chapters.md'), 'utf8');
  const triageDoc = fs.readFileSync(path.join(SOURCE, 'references', 'text-triage-fallback.md'), 'utf8');
  assert.ok(skillDoc.split('\n').length <= 160, `SKILL.md 超过 160 行精简预算（当前 ${skillDoc.split('\n').length}）`);
  assert.ok(skillDoc.length <= 12500, `SKILL.md 超过 12500 字符精简硬顶（当前 ${skillDoc.length}）`);
  assert.ok(parallelDoc.includes('总控派单会话（Dispatcher）'), 'parallel-chapters.md 缺少总控派单标准流程');
  assert.ok(parallelDoc.includes('/tmp/kikusub_<章名>'), 'parallel-chapters.md 缺少按章名隔离临时目录规范');
  assert.ok(parallelDoc.includes('rm -rf "/tmp/kikusub_<章名>"'), 'parallel-chapters.md 缺少完工清理临时目录命令');
  assert.ok(triageDoc.includes('/tmp/kikusub_<章名>/patch.json'), 'text-triage-fallback.md 缺少统一临时目录路径');
  assert.ok(skillDoc.includes('FS_NOT_TEXT') && skillDoc.includes('binary file') && skillDoc.includes('立即切换通道 C'), 'SKILL.md 缺少读音频报错零重试切换通道 C 规则');
  assert.ok(!skillDoc.includes('200 步'), 'SKILL.md 仍残留旧的 200 步口径');
  assert.ok(parallelDoc.includes('export-windows` 不接受 `--chapter`'), 'parallel-chapters.md 缺少 export-windows 不接受 --chapter 的约束');
  assert.ok(parallelDoc.includes('全片全局条号'), 'parallel-chapters.md 缺少 export-windows 返回全局条号的防错位警示');
  assert.ok(parallelDoc.includes('跳过 `SKILL.md §2.2` 开头的 `kikusub checkpoint`'), 'parallel-chapters.md 缺少并行期跳过 checkpoint 防 409 约束');
  assert.ok(parallelDoc.includes('windows[].pending_qa'), 'parallel-chapters.md 缺少随窗 pending_qa 规范');
  assert.ok(parallelDoc.includes('kikusub qa mark --ids'), 'parallel-chapters.md 缺少并行 qa mark 规范');
  assert.ok(parallelDoc.includes('kikusub handoff add --chapter "<章名>" --lease <lease_id>'), 'parallel-chapters.md 缺少并行 handoff add --lease 规范');
  assert.ok(parallelDoc.includes('必须当场执行'), 'parallel-chapters.md 缺少 handoff add 必须当场落盘约束');
  assert.ok(parallelDoc.includes('kikusub chapters status --chapter "<章名>" --json'), 'parallel-chapters.md 缺少 chapters status 完工自检');
  assert.ok(parallelDoc.includes('cues-patch --file'), 'parallel-chapters.md 缺少 cues-patch 最小 JSON 速查');
  assert.ok(parallelDoc.includes('非 `edits`'), 'parallel-chapters.md 缺少 items 非 edits 说明');
  assert.ok(parallelDoc.includes('chapter.start <= qa.start < chapter.end'), 'parallel-chapters.md 缺少跨章 QA 按起点归属公式');
  assert.ok(parallelDoc.includes('crosses_window_end'), 'parallel-chapters.md 缺少 crosses_window_end 说明');
  assert.ok(!skillDoc.includes('kikusub batch'), 'SKILL.md 不应包含被禁用的 kikusub batch');
  assert.ok(!skillDoc.includes('kikusub anki'), 'SKILL.md 不应包含被禁用的 kikusub anki');
  assert.ok(!skillDoc.includes('kikusub ui'), 'SKILL.md 不应包含被禁用的 kikusub ui');
  assert.ok(skillDoc.includes('Standard 核心通道'), '缺少 Standard 主链路');
  assert.ok(skillDoc.includes('references/sensitive-mode.md'), '缺少 Sensitive 模式按需路由指针');
  assert.ok(skillDoc.includes('kikusub mode sensitive'), '缺少强制敏感隔离命令');
  assert.ok(sensitiveDoc.includes('Sensitive Zero-Leak Mode SOP'), '缺少 Sensitive Zero-Leak Mode SOP');
  assert.ok(sensitiveDoc.includes('绝不读取敏感帧原图'), '缺少零泄露红线声明');
  assert.ok(triageDoc.includes('next_action'), '缺少 rescue next_action 决策表约束');
  assert.ok(triageDoc.includes('export.exported_path'), '缺少 Tier 3 export.exported_path 精确路径约束');
  assert.ok(triageDoc.includes('exports[].exported_path'), '缺少 Tier 3 双耳 exports[].exported_path 约束');
  assert.ok(triageDoc.includes('--export-track L,R'), '缺少 Tier 3 --export-track L,R 双耳独立导出约束');
  assert.ok(triageDoc.includes('divergence_clusters'), '缺少 cues --with-b divergence_clusters 触发条件');
  assert.ok(skillDoc.includes('client:view_file'), '缺少 Tier 3 client:view_file 音频读取通道约束');
  assert.ok(skillDoc.includes('style_warnings'), '缺少 style_warnings 核查约束');
  assert.ok(skillDoc.includes('missing_target_count'), '缺少专名未译人工确认约束');
  assert.ok(skillDoc.includes('active_profile'), '缺少 style status active_profile 核对约束');
  assert.ok(skillDoc.includes('KIKUSUB_PROJECT'), '缺少多工程并行锁定指引');
  assert.ok(skillDoc.includes('--vocals --channels side'), '缺少侧声道与纯人声联用听音阶梯指引');
  const cliRef = fs.readFileSync(path.join(SOURCE, 'references', 'cli-reference.md'), 'utf8');
  assert.ok(cliRef.includes('--project'), 'cli-reference.md 缺少 --project 说明');
  assert.ok(cliRef.includes('--channels auto\\|lr\\|mono\\|side'), 'cli-reference.md 缺少 side 声道模式说明');
  assert.ok(cliRef.includes('items'), 'cli-reference.md 缺少 cues --json items 字段说明');
  assert.ok(cliRef.includes('--no-metrics'), 'cli-reference.md 缺少 cues --no-metrics 说明');
  assert.ok(cliRef.includes('divergence_clusters'), 'cli-reference.md 缺少 divergence_clusters 说明');
  assert.ok(cliRef.includes('--export-track L,R'), 'cli-reference.md 缺少 --export-track L,R 说明');
  assert.ok(cliRef.includes('pending_qa_count'), 'cli-reference.md 缺少 export-windows pending_qa_count 说明');
});

/**
 * 句首语气词收尾必须写进 SOP（2026-12-09）。
 *
 * 为什么值得一条测试：`clean-fillers` 是在 `clean-punct` 之后、`export` 之前的那一步，
 * 忘掉它不会报错——只是交付的字幕里继续留着「あっ」「あー」。改技能时最容易漏掉
 * 这种「不加也不炸」的步骤，所以在这里钉死命令与两条口径。
 */
test('SOP 里有句首语气词收尾这一步', () => {
  const skillDoc = fs.readFileSync(path.join(SOURCE, 'SKILL.md'), 'utf8');
  const sensitiveDoc = fs.readFileSync(path.join(SOURCE, 'references', 'sensitive-mode.md'), 'utf8');
  assert.ok(skillDoc.includes('kikusub clean-fillers'), 'SOP 缺少 clean-fillers 命令');
  assert.ok(
    sensitiveDoc.includes('kikusub clean-fillers --chapter "<章名>" --apply --json'),
    'Sensitive SOP 缺少 clean-fillers 的应用式（带作用域锁）',
  );
  // 两条口径：默认安全档（不连带删有实义的词）、删完起点不动
  assert.ok(skillDoc.includes('--tier all'), 'SOP 没有说明 --tier all 的风险');
  assert.ok(skillDoc.includes('删完起点不动'), 'SOP 没有说明「只改文本、时间码不动」');
  // 顺序：Standard §1.5/1.6 中 clean-fillers（译前）与 clean-punct（导出前）都在 export 之前
  const fillerStdAt = skillDoc.indexOf('kikusub clean-fillers --apply --json');
  const punctAt = skillDoc.indexOf('kikusub clean-punct --chapter "<章名>" --tracks both --apply --json');
  const exportAt = skillDoc.indexOf('kikusub export srt --format SRT --track both --lang zh-Hans --json');
  assert.ok(fillerStdAt >= 0 && punctAt >= 0 && exportAt >= 0, '三条命令没有同时出现在 Standard SOP');
  assert.ok(fillerStdAt < exportAt, 'clean-fillers 必须在 export 之前');
  assert.ok(punctAt < exportAt, 'clean-punct 必须在 export 之前');

  const cliRef = fs.readFileSync(path.join(SOURCE, 'references', 'cli-reference.md'), 'utf8');
  assert.ok(cliRef.includes('`kikusub clean-fillers`'), 'cli-reference 表格缺 clean-fillers 一行');
  assert.ok(cliRef.includes('`kikusub fillers`'), 'cli-reference 表格缺 fillers 一行');
  // add 没有 --tier 这条最容易写错，文档里必须明写
  assert.ok(cliRef.includes('没有 `--tier`'), 'cli-reference 没写清 fillers add 没有 --tier');
});

/**
 * 个人词库的 CLI 必须写进技能（2026-12-09）。
 *
 * `lexicon` 与 `glossary` 的边界是这套技能里最容易讲混的一处：一个是「本片专名必须
 * 统一」的法条，一个是跨片的提示。文档两边都写清之后，再加一条断言把「四个子命令、
 * 两个口径、敏感模式只走文件」钉住——改技能时漏掉任意一条，模型就会把个人词库
 * 当成自动替换表用，或把 `--term` 的明文参数发进 shell history。
 */
test('SOP 里有个人词库这一步，且与 glossary 分得清', () => {
  const skillDoc = fs.readFileSync(path.join(SOURCE, 'SKILL.md'), 'utf8');
  assert.ok(skillDoc.includes('kikusub lexicon add'), 'SOP 缺少 lexicon add');
  assert.ok(skillDoc.includes('kikusub lexicon search'), 'SOP 缺少 lexicon search');
  assert.ok(skillDoc.includes('kikusub lexicon match'), 'SOP 缺少 lexicon match');
  assert.ok(skillDoc.includes('kikusub lexicon export --out'), 'SOP 缺少 lexicon export 的文件口径');
  // 两个口径：search 给人翻找、match 只认 term 与 wrong_forms
  assert.ok(skillDoc.includes('是两个口径'), 'SOP 没写清 search 与 match 是两个口径');
  assert.ok(skillDoc.includes('只认 `term` 与 `wrong_forms`'), 'SOP 没写清 match 只认哪些字段');
  // 与 glossary 的边界：一个法条、一个提示
  assert.ok(skillDoc.includes('不是法条'), 'SOP 没写清个人词库是提示不是法条');
  // 敏感模式：add 只许 --file
  const sensitiveDoc = fs.readFileSync(path.join(SOURCE, 'references', 'sensitive-mode.md'), 'utf8');
  assert.ok(
    sensitiveDoc.includes('kikusub lexicon add --file'),
    'Sensitive SOP 没写敏感模式下 lexicon add 只走 --file',
  );

  const cliRef = fs.readFileSync(path.join(SOURCE, 'references', 'cli-reference.md'), 'utf8');
  assert.ok(cliRef.includes('`kikusub lexicon`'), 'cli-reference 表格缺 lexicon 一行');
  assert.ok(cliRef.includes('kikusub lexicon export --json'), 'cli-reference 缺 lexicon export 的字段清单');
  assert.ok(
    cliRef.includes('只回条数与 id 摘要'),
    'cli-reference 没写清敏感模式下 lexicon 的脱敏口径',
  );

  // 词库治理全能力对齐契约（2026-12-27）
  const assetDoc = fs.readFileSync(path.join(SOURCE, 'references', 'asset-workflows.md'), 'utf8');
  assert.ok(assetDoc.includes('kikusub lexicon audit'), 'asset-workflows 缺少 lexicon audit');
  assert.ok(
    assetDoc.includes('kikusub lexicon family link --file'),
    'asset-workflows 缺少 lexicon family link --file',
  );
  assert.ok(
    assetDoc.includes('relation_notes') || assetDoc.includes('note'),
    'asset-workflows 缺少自由关系备注说明',
  );
  assert.ok(assetDoc.includes('12 条'), 'asset-workflows 缺少单卡 12 条关联上限提示');
  assert.ok(
    assetDoc.includes('parent_id') && assetDoc.includes('related_ids'),
    'asset-workflows 没写清禁止用 lexicon update 直接改关系字段',
  );
  assert.ok(cliRef.includes('audit'), 'cli-reference 缺少 audit');
  assert.ok(cliRef.includes('family link'), 'cli-reference 缺少 family link');
  assert.ok(cliRef.includes('audio'), 'cli-reference 缺少 audio 子命令');
  assert.ok(cliRef.includes('--note'), 'cli-reference 缺少 --note 参数');
  assert.ok(cliRef.includes('--file'), 'cli-reference 缺少 --file 参数');

  // 风格校准库全能力对齐契约（2026-12-27）
  assert.ok(cliRef.includes('style audit') || cliRef.includes('audit [--profile P]'), 'cli-reference 缺少 style audit');
  assert.ok(cliRef.includes('batch-delete --ids'), 'cli-reference 缺少 style batch-delete');
  assert.ok(cliRef.includes('lint [--file F'), 'cli-reference 缺少 style lint');
  assert.ok(cliRef.includes('film-metrics --total-cues'), 'cli-reference 缺少 style film-metrics');
  assert.ok(cliRef.includes('--banned-zh-file'), 'cli-reference 缺少 --banned-zh-file');
  assert.ok(cliRef.includes('--resolved'), 'cli-reference 缺少 --resolved');
  assert.ok(assetDoc.includes('kikusub style audit'), 'asset-workflows 缺少 style audit');
  assert.ok(assetDoc.includes('kikusub style lint'), 'asset-workflows 缺少 style lint');
  assert.ok(assetDoc.includes('kikusub style film-metrics'), 'asset-workflows 缺少 style film-metrics');
  assert.ok(assetDoc.includes('--banned-zh-file'), 'asset-workflows 缺少 --banned-zh-file');
});

/**
 * Q4-S4 消融瘦身守卫（2026-12-13）：
 * - 声道优先急救 `kikusub rescue --from T1 --to T2 --engine whisper` 写入 SOP 与 cli-reference；
 * - 默认链路不再把 `local-llm arbitrate` / `local-llm structure` 作为必跑命令，防止退回负优化。
 */
test('SOP 已瘦身：声道急救优先，移除默认 arbitrate / structure 必跑命令', () => {
  const skillDoc = fs.readFileSync(path.join(SOURCE, 'SKILL.md'), 'utf8');
  const sensitiveDoc = fs.readFileSync(path.join(SOURCE, 'references', 'sensitive-mode.md'), 'utf8');
  const triageDoc = fs.readFileSync(path.join(SOURCE, 'references', 'text-triage-fallback.md'), 'utf8');
  assert.ok(
    triageDoc.includes('kikusub rescue --from T1 --to T2 --engine whisper'),
    '分片急救 SOP 缺少声道优先急救命令示例',
  );
  assert.ok(
    sensitiveDoc.includes('默认不再执行 `local-llm arbitrate`'),
    'Sensitive SOP 未明确移除默认 arbitrate',
  );
  assert.ok(
    sensitiveDoc.includes('默认不再执行 `local-llm structure`'),
    'Sensitive SOP 未明确移除默认 structure',
  );
  for (const doc of [skillDoc, sensitiveDoc, triageDoc]) {
    assert.ok(
      !doc.includes('kikusub local-llm arbitrate '),
      'SOP 中不应再把 local-llm arbitrate 写为默认执行命令',
    );
    assert.ok(
      !doc.includes('kikusub local-llm structure '),
      'SOP 中不应再把 local-llm structure 写为默认执行命令',
    );
  }

  const cliRef = fs.readFileSync(path.join(SOURCE, 'references', 'cli-reference.md'), 'utf8');
  assert.ok(cliRef.includes('`kikusub rescue`'), 'cli-reference 表格缺 rescue 一行');
  assert.ok(cliRef.includes('kikusub rescue --json'), 'cli-reference 缺 rescue --json 字段速查');
});

test('Standard 模式硬约束：严禁走 local-llm 润色翻译、索引防漂移、收尾必跑 qa timeline', () => {
  const skillDoc = fs.readFileSync(path.join(SOURCE, 'SKILL.md'), 'utf8');
  assert.ok(
    skillDoc.includes('Standard 模式严禁调用 `kikusub local-llm polish` / `local-llm translate`'),
    'SOP 缺少 Standard 模式禁调 local-llm polish/translate 的硬禁令',
  );
  assert.ok(
    skillDoc.includes('kikusub relay export --kind translate'),
    'SOP 缺少 Standard 模式人工外带中转（relay）备选路径',
  );
  assert.ok(
    skillDoc.includes('必须重新执行 `kikusub cues --json` 刷新条号'),
    'SOP 缺少增删条后刷新索引的防漂移铁律',
  );
  assert.ok(
    skillDoc.includes('kikusub qa timeline --json'),
    'SOP 缺少收尾 qa timeline 自检命令',
  );
  const triageDoc = fs.readFileSync(path.join(SOURCE, 'references', 'text-triage-fallback.md'), 'utf8');
  assert.ok(
    triageDoc.includes('kikusub qa triage --auto-adopt --json'),
    'SOP 缺少 QA v2 统一分诊 qa triage 命令',
  );
  assert.ok(
    skillDoc.includes('kikusub qa final --json'),
    'SOP 缺少终检红绿灯 qa final 命令',
  );
  assert.ok(
    skillDoc.includes('模糊音节须结合前后句语义核验'),
    'SOP 缺少通用语义核验规范',
  );
  const cliRef = fs.readFileSync(path.join(SOURCE, 'references', 'cli-reference.md'), 'utf8');
  assert.ok(cliRef.includes('--allow-missing-glossary'), 'cli-reference 缺少 --allow-missing-glossary 说明');
  assert.ok(cliRef.includes('--allow-unreviewed'), 'cli-reference 缺少 --allow-unreviewed 说明');
  assert.ok(cliRef.includes('kikusub qa garble --json'), 'cli-reference 缺少 qa garble --json 说明');
  assert.ok(cliRef.includes('kikusub qa final --json'), 'cli-reference 缺少 qa final --json 说明');
  assert.ok(
    !skillDoc.includes('kikusub qa timeline --preset standard'),
    'SOP 不应再写废弃的 qa timeline --preset standard',
  );
  assert.ok(
    skillDoc.includes('kikusub glossary scan --json && kikusub glossary apply --json'),
    'SOP 缺少专名词表 scan/apply 生效门禁',
  );
  assert.ok(
    skillDoc.includes('严禁自行新建覆盖全片的假章节或擅自改做全片'),
    'SOP 缺少目标章节不存在时的停步询问红线',
  );
  // 字数/体量预算：避免 SKILL.md 再度膨胀成大白话长文
  const lineCount = skillDoc.split('\n').length;
  assert.ok(lineCount <= 260, `SKILL.md 超过精简预算（当前 ${lineCount} 行 > 260 行）`);
});

test('默认目标根是 DSH 会扫描的 ~/.agents/skills', () => {
  const home = path.join(os.tmpdir(), 'kikusub-home');
  const target = defaultTargetDir({ home });
  assert.equal(target, path.join(home, '.agents', 'skills', 'kikusub-subtitle'));
  // 回归：曾经装到 ~/.claude/skills，那是 Claude Code 的根，DSH 不扫，
  // 表现就是目录、文件、权限全对，但 / 斜杠菜单里永远没有 kikusub-subtitle。
  assert.ok(!target.includes(`${path.sep}.claude${path.sep}`), '目标根不能是 ~/.claude/skills');
});

test('未安装时 status 报告未安装', () => {
  const targetDir = path.join(tmpdir(), 'skills', 'kikusub-subtitle');
  const st = status({ sourceDir: SOURCE, targetDir });
  assert.equal(st.installed, false);
  assert.equal(st.upToDate, false);
  assert.equal(st.targetDir, targetDir);
});

test('install 复制文件并写入 paths.json', () => {
  const root = tmpdir();
  const targetDir = path.join(root, 'skills', 'kikusub-subtitle');
  const st = install({
    sourceDir: SOURCE,
    targetDir,
    paths: { output_dir: '/tmp/out', export_dir: '/tmp/deliver' },
  });

  assert.equal(st.installed, true);
  assert.equal(st.upToDate, true);
  assert.ok(fs.existsSync(path.join(targetDir, 'SKILL.md')));
  assert.ok(fs.existsSync(path.join(targetDir, 'references', 'digest.md')));

  const paths = JSON.parse(fs.readFileSync(path.join(targetDir, 'references', 'paths.json'), 'utf8'));
  assert.equal(paths.output_dir, '/tmp/out');
  assert.equal(paths.export_dir, '/tmp/deliver');
  assert.ok(paths.installed_at > 0);
  assert.equal(st.paths.output_dir, '/tmp/out');
});

test('重复安装是幂等的，且用最新目录覆盖', () => {
  const root = tmpdir();
  const targetDir = path.join(root, 'skills', 'kikusub-subtitle');
  install({ sourceDir: SOURCE, targetDir, paths: { output_dir: '/a', export_dir: '/b' } });
  const st = install({ sourceDir: SOURCE, targetDir, paths: { output_dir: '/c', export_dir: '/d' } });

  assert.equal(st.paths.output_dir, '/c');
  // 不会因为重复安装多出文件
  const files = listFiles(targetDir).filter((f) => f !== 'references/paths.json');
  assert.deepEqual(files, listFiles(SOURCE));
});

test('随包文件变了会标记为需要更新', () => {
  const root = tmpdir();
  const targetDir = path.join(root, 'skills', 'kikusub-subtitle');
  install({ sourceDir: SOURCE, targetDir, paths: {} });

  // 模拟"装了旧版本"：往目标里改一个文件大小
  fs.appendFileSync(path.join(targetDir, 'SKILL.md'), '\n<!-- 旧版本 -->\n');
  const st = status({ sourceDir: SOURCE, targetDir });
  assert.equal(st.installed, true);
  assert.equal(st.upToDate, false);
});

test('源目录缺 SKILL.md 时拒绝安装', () => {
  const empty = tmpdir();
  assert.throws(() => install({ sourceDir: empty, targetDir: path.join(tmpdir(), 'x') }), /不完整/);
});

test('digest 文档里的自测向量是对的', () => {
  const crypto = require('node:crypto');
  const doc = fs.readFileSync(path.join(SOURCE, 'references', 'digest.md'), 'utf8');
  const expected = crypto
    .createHash('sha256')
    .update('1\tおはよう\n2\tまたね', 'utf8')
    .digest('hex');
  assert.ok(doc.includes(expected), `digest.md 里的固定值过期了，应为 ${expected}`);
});

test('忽略源目录与目标目录中的 .DS_Store / ._* 系统元数据文件，不误报需更新', () => {
  const root = tmpdir();
  const srcDir = path.join(root, 'src-skill');
  const targetDir = path.join(root, 'skills', 'kikusub-subtitle');
  fs.cpSync(SOURCE, srcDir, { recursive: true });
  fs.writeFileSync(path.join(srcDir, '.DS_Store'), 'x'.repeat(6148));
  fs.writeFileSync(path.join(srcDir, 'references', '._digest.md'), 'appledouble');

  const st1 = install({ sourceDir: srcDir, targetDir, paths: {} });
  assert.equal(st1.upToDate, true);
  assert.equal(fs.existsSync(path.join(targetDir, '.DS_Store')), false);
  assert.equal(fs.existsSync(path.join(targetDir, 'references', '._digest.md')), false);

  // 模拟 Finder 打开目标目录后新生成了不同大小的 .DS_Store
  fs.writeFileSync(path.join(targetDir, '.DS_Store'), 'y'.repeat(8196));
  const st2 = status({ sourceDir: srcDir, targetDir });
  assert.equal(st2.installed, true);
  assert.equal(st2.upToDate, true);
});

test('SHA-256 检测同字节数改动与目标目录残留多余文件', () => {
  const root = tmpdir();
  const srcDir = path.join(root, 'src-skill');
  const targetDir = path.join(root, 'skills', 'kikusub-subtitle');
  fs.cpSync(SOURCE, srcDir, { recursive: true });

  const digestPath = path.join(srcDir, 'references', 'digest.md');
  const orig = fs.readFileSync(digestPath, 'utf8');
  install({ sourceDir: srcDir, targetDir, paths: {}, appVersion: '1.1.0' });

  // 1. 同字节数替换
  const targetDigestPath = path.join(targetDir, 'references', 'digest.md');
  const tweaked = orig.replace('おはよう', 'おやすみ');
  assert.equal(Buffer.byteLength(tweaked, 'utf8'), Buffer.byteLength(orig, 'utf8'));
  fs.writeFileSync(targetDigestPath, tweaked, 'utf8');

  const st1 = status({ sourceDir: srcDir, targetDir, appVersion: '1.1.0' });
  assert.equal(st1.upToDate, false);
  assert.equal(st1.state, 'customized');
  assert.ok(st1.changedFiles.includes('references/digest.md'));

  // 2. 恢复一致后写入多余文件
  fs.writeFileSync(targetDigestPath, orig, 'utf8');
  fs.writeFileSync(path.join(targetDir, 'references', 'extra.md'), 'extra\n', 'utf8');
  const st2 = status({ sourceDir: srcDir, targetDir, appVersion: '1.1.0' });
  assert.equal(st2.upToDate, false);
  assert.equal(st2.state, 'customized');
  assert.ok(st2.changedFiles.includes('references/extra.md'));
});

test('五态完整流转：not_installed -> up_to_date -> outdated -> customized -> newer_installed', () => {
  const root = tmpdir();
  const srcDir = path.join(root, 'src-skill');
  const targetDir = path.join(root, 'skills', 'kikusub-subtitle');
  fs.cpSync(SOURCE, srcDir, { recursive: true });

  // 1. not_installed
  assert.equal(status({ sourceDir: srcDir, targetDir, appVersion: '1.1.0' }).state, 'not_installed');

  // 2. up_to_date
  const stInstalled = install({ sourceDir: srcDir, targetDir, paths: {}, appVersion: '1.1.0' });
  assert.equal(stInstalled.state, 'up_to_date');
  assert.equal(stInstalled.upToDate, true);

  // 3. 模拟随包更新 -> outdated
  fs.appendFileSync(path.join(srcDir, 'SKILL.md'), '\n<!-- bundled v1.2 -->\n');
  const stOutdated = status({ sourceDir: srcDir, targetDir, appVersion: '1.2.0' });
  assert.equal(stOutdated.state, 'outdated');
  assert.equal(stOutdated.updateAvailable, true);
  assert.ok(stOutdated.changedFiles.includes('SKILL.md'));

  // 4. 模拟本地修改 -> customized（且此时 updateAvailable 为 true）
  fs.appendFileSync(path.join(targetDir, 'SKILL.md'), '\n<!-- local edit -->\n');
  const stCustomized = status({ sourceDir: srcDir, targetDir, appVersion: '1.2.0' });
  assert.equal(stCustomized.state, 'customized');
  assert.equal(stCustomized.updateAvailable, true);

  // 5. 模拟打开旧版 App（appVersion 1.0.0 < installedAppVersion 1.1.0）-> newer_installed
  const stNewer = status({ sourceDir: srcDir, targetDir, appVersion: '1.0.0' });
  assert.equal(stNewer.state, 'newer_installed');
});

test('保护性覆盖与非污染备份轮转（最多保留 5 份）', () => {
  const root = tmpdir();
  const srcDir = path.join(root, 'src-skill');
  const skillsParent = path.join(root, 'skills');
  const targetDir = path.join(skillsParent, 'kikusub-subtitle');
  const backupDir = path.join(root, 'app-data', 'skill-backups');
  fs.cpSync(SOURCE, srcDir, { recursive: true });

  install({ sourceDir: srcDir, targetDir, paths: { output_dir: '/out' }, appVersion: '1.1.0' });
  const targetSkill = path.join(targetDir, 'SKILL.md');
  fs.appendFileSync(targetSkill, '\n<!-- custom note -->\n');

  // force: false 拒绝覆盖且不改磁盘
  const blocked = install({ sourceDir: srcDir, targetDir, paths: {}, appVersion: '1.1.0', force: false, backupDir });
  assert.equal(blocked.ok, false);
  assert.equal(blocked.needsConfirm, true);
  assert.equal(blocked.reason, 'customized');
  assert.ok(fs.readFileSync(targetSkill, 'utf8').includes('<!-- custom note -->'));
  assert.equal(fs.existsSync(backupDir), false);

  // 连续 force: true 备份 7 次，只保留最近 5 份且 ~/.agents/skills 下无备份目录
  for (let i = 0; i < 7; i += 1) {
    fs.appendFileSync(targetSkill, `\n<!-- edit ${i} -->\n`);
    const res = install({
      sourceDir: srcDir,
      targetDir,
      paths: { output_dir: '/out' },
      appVersion: '1.1.0',
      force: true,
      backupDir,
    });
    assert.equal(res.ok, true);
    assert.ok(res.backupPath && res.backupPath.startsWith(backupDir));
    assert.equal(fs.existsSync(path.join(res.backupPath, 'SKILL.md')), true);
  }

  assert.deepEqual(fs.readdirSync(skillsParent), ['kikusub-subtitle']);
  const backups = fs.readdirSync(backupDir).filter((n) => n.startsWith('kikusub-subtitle-'));
  assert.equal(backups.length, 5);
});
