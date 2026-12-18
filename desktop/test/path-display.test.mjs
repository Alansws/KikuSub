import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');

function read(rel) {
  return fs.readFileSync(path.join(root, rel), 'utf8');
}

describe('设置页路径格式化与 PathDisplay 回归守卫', () => {
  it('contractHome 折叠 /Users/<name> 与 /home/<name>，非路径原样返回', async () => {
    const { contractHome } = await import('../renderer/src/lib/formatPath.ts');
    assert.equal(contractHome('/Users/sws/Library/Application Support/KikuSub'), '~/Library/Application Support/KikuSub');
    assert.equal(contractHome('/home/alice/videos/ep01/'), '~/videos/ep01');
    assert.equal(contractHome('跟随导出文件夹'), '跟随导出文件夹');
    assert.equal(contractHome('—'), '—');
    assert.equal(contractHome(''), '');
  });

  it('splitMiddlePath 保留末 2 级永不被切，短路径不拆 prefix', async () => {
    const { splitMiddlePath } = await import('../renderer/src/lib/formatPath.ts');

    const long = splitMiddlePath('/Users/sws/Library/Application Support/KikuSub/exports');
    assert.equal(long.isPath, true);
    assert.equal(long.contracted, '~/Library/Application Support/KikuSub/exports');
    assert.equal(long.prefix, '~/Library/Application Support/');
    assert.equal(long.tail, 'KikuSub/exports');

    const zh = splitMiddlePath('/Users/sws/Library/Application Support/字幕 工作区/我的导出/成片');
    assert.equal(zh.isPath, true);
    assert.equal(zh.tail, '我的导出/成片');

    const short = splitMiddlePath('/Users/sws/Downloads/models');
    assert.equal(short.isPath, true);
    assert.equal(short.prefix, '');
    assert.equal(short.tail, '~/Downloads/models');

    const placeholder = splitMiddlePath('跟随导出文件夹');
    assert.equal(placeholder.isPath, false);
    assert.equal(placeholder.tail, '跟随导出文件夹');
  });

  it('PathManager / HardwareMetrics / AgentPanel 不再残留旧尾部死切样式', () => {
    const pm = read('renderer/src/components/settings/env/PathManager.svelte');
    const hm = read('renderer/src/components/settings/env/HardwareMetrics.svelte');
    const ap = read('renderer/src/components/settings/ai/AgentPanel.svelte');
    assert.doesNotMatch(pm, /\.path-trunc/);
    assert.doesNotMatch(hm, /\.ffmpeg-path/);
    assert.doesNotMatch(ap, /\.path-trunc|\.cli-cmd/);
    assert.match(pm, /<PathDisplay/);
    assert.match(hm, /<PathDisplay/);
    assert.match(ap, /<PathDisplay/);
  });
});
