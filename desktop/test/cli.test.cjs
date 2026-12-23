'use strict';

/** ~/.local/bin/kikusub 安装器：软链语义、冲突保护、PATH 提示。 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const cli = require('../main/cli.cjs');

function sandbox() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-cli-'));
  const home = path.join(root, 'home');
  const target = path.join(root, 'KikuSub.app', 'Contents', 'MacOS', 'kikusub');
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, '#!/bin/sh\n', { mode: 0o755 });
  fs.mkdirSync(home, { recursive: true });
  return { root, home, target };
}

test('targetPath: packaged 在 Resources/bin（避开 MacOS/KikuSub 大小写冲突）', () => {
  assert.equal(
    cli.targetPath({ isPackaged: true, execPath: '/Applications/KikuSub.app/Contents/MacOS/KikuSub' }),
    '/Applications/KikuSub.app/Contents/Resources/bin/kikusub',
  );
  assert.equal(
    cli.targetPath({ isPackaged: false, execPath: '/x/y', repoRoot: '/repo' }),
    '/repo/build/pack/dist/kikusub',
  );
});

test('install 建立软链，status 反映 upToDate', () => {
  const { home, target } = sandbox();
  assert.equal(cli.status({ home, target, pathEnv: '' }).installed, false);

  cli.install({ home, target });
  const state = cli.status({ home, target, pathEnv: '' });
  assert.equal(state.installed, true);
  assert.equal(state.upToDate, true);
  assert.equal(state.conflict, false);
  assert.equal(fs.realpathSync(cli.linkPath(home)), fs.realpathSync(target));
  assert.equal(fs.lstatSync(cli.linkPath(home)).isSymbolicLink(), true);
});

test('install 遇到同名普通文件时拒绝覆盖', () => {
  const { home, target } = sandbox();
  fs.mkdirSync(cli.binDir(home), { recursive: true });
  fs.writeFileSync(cli.linkPath(home), 'user file');
  assert.throws(() => cli.install({ home, target }), /不是软链/);
  assert.equal(fs.readFileSync(cli.linkPath(home), 'utf8'), 'user file');
  assert.equal(cli.status({ home, target, pathEnv: '' }).conflict, true);
});

test('install 目标不存在时拒绝', () => {
  const { home } = sandbox();
  assert.throws(() => cli.install({ home, target: path.join(home, 'missing') }), /找不到/);
});

test('uninstall 只删指向当前目标的软链', () => {
  const { root, home, target } = sandbox();
  cli.install({ home, target });
  assert.equal(cli.uninstall({ home, target }).removed, true);
  assert.equal(cli.status({ home, target, pathEnv: '' }).installed, false);

  const other = path.join(root, 'other-kikusub');
  fs.writeFileSync(other, '#!/bin/sh\n');
  fs.symlinkSync(other, cli.linkPath(home));
  assert.throws(() => cli.uninstall({ home, target }), /别的程序/);
  assert.equal(fs.existsSync(cli.linkPath(home)), true);
});

test('inPath 同时接受原路径与 realpath', () => {
  const { home } = sandbox();
  const dir = cli.binDir(home);
  assert.equal(cli.status({ home, target: '', pathEnv: dir }).inPath, true);
  assert.equal(cli.status({ home, target: '', pathEnv: '/usr/bin:/bin' }).inPath, false);
});

test('pathHint 给出 zshrc 命令与兜底说明', () => {
  const { home } = sandbox();
  const hint = cli.pathHint({ home });
  assert.match(hint.command, /\.zshrc/);
  assert.match(hint.line, /\$HOME\/\.local\/bin/);
  assert.ok(hint.note.includes('默认不在 PATH'));
});

test('静态 shell RC 扫描修复 Finder 启动误报，且忽略纯注释行', () => {
  const { home } = sandbox();
  // 空 home
  const s0 = cli.status({ home, target: '', pathEnv: '/usr/bin:/bin' });
  assert.equal(s0.inPath, false);
  assert.equal(s0.pathConfigured, false);

  // 纯注释行不误判
  fs.writeFileSync(path.join(home, '.zshrc'), '# export PATH="$HOME/.local/bin:$PATH"\n', 'utf8');
  const sComment = cli.status({ home, target: '', pathEnv: '/usr/bin:/bin' });
  assert.equal(sComment.inPath, false);
  assert.equal(sComment.pathConfigured, false);

  // 有效 export PATH
  fs.writeFileSync(path.join(home, '.zshrc'), 'export PATH="$HOME/.local/bin:$PATH"\n', 'utf8');
  const sExport = cli.status({ home, target: '', pathEnv: '/usr/bin:/bin' });
  assert.equal(sExport.inPath, true);
  assert.equal(sExport.pathConfigured, true);
  assert.equal(sExport.pathSource, '~/.zshrc');

  // zsh path=(...) 数组写法
  fs.unlinkSync(path.join(home, '.zshrc'));
  fs.writeFileSync(path.join(home, '.zprofile'), 'path=($HOME/.local/bin $path)\n', 'utf8');
  const sArray = cli.status({ home, target: '', pathEnv: '/usr/bin:/bin' });
  assert.equal(sArray.inPath, true);
  assert.equal(sArray.pathConfigured, true);
  assert.equal(sArray.pathSource, '~/.zprofile');
});

test('configurePath 幂等写入 ~/.zshrc（含原文件末尾无换行场景）', () => {
  const { home } = sandbox();
  const zshrc = path.join(home, '.zshrc');
  fs.writeFileSync(zshrc, 'alias ll="ls -la"', 'utf8'); // 末尾无换行

  const r1 = cli.configurePath({ home });
  assert.equal(r1.ok, true);
  assert.equal(r1.alreadyConfigured, false);
  assert.equal(r1.file, '~/.zshrc');

  const content1 = fs.readFileSync(zshrc, 'utf8');
  assert.ok(content1.startsWith('alias ll="ls -la"\n\n# Added by KikuSub\n'));
  assert.ok(content1.endsWith('export PATH="$HOME/.local/bin:$PATH"\n'));

  // 二次调用幂等不重复追加
  const r2 = cli.configurePath({ home });
  assert.equal(r2.ok, true);
  assert.equal(r2.alreadyConfigured, true);
  assert.equal(fs.readFileSync(zshrc, 'utf8'), content1);
});

test('status 准确识别 brokenLink 与 pointsToOtherKikusub，uninstall 允许安全清理', () => {
  const { root, home, target } = sandbox();
  const otherAppBin = path.join(root, 'Other', 'KikuSub.app', 'Contents', 'Resources', 'bin', 'kikusub');
  fs.mkdirSync(path.dirname(otherAppBin), { recursive: true });
  fs.writeFileSync(otherAppBin, '#!/bin/sh\n', { mode: 0o755 });

  // 指向另一处 KikuSub.app
  fs.mkdirSync(cli.binDir(home), { recursive: true });
  fs.symlinkSync(otherAppBin, cli.linkPath(home));
  const stOther = cli.status({ home, target, pathEnv: '' });
  assert.equal(stOther.installed, true);
  assert.equal(stOther.upToDate, false);
  assert.equal(stOther.brokenLink, false);
  assert.equal(stOther.pointsToOtherKikusub, true);
  assert.equal(stOther.rawTarget, otherAppBin);

  // 允许卸载指向另一处 KikuSub.app 的软链
  assert.equal(cli.uninstall({ home, target }).removed, true);

  // 悬空软链
  fs.symlinkSync(otherAppBin, cli.linkPath(home));
  fs.unlinkSync(otherAppBin);
  const stBroken = cli.status({ home, target, pathEnv: '' });
  assert.equal(stBroken.installed, true);
  assert.equal(stBroken.brokenLink, true);
  assert.equal(stBroken.pointsToOtherKikusub, false);
  assert.equal(cli.uninstall({ home, target }).removed, true);

  // 仍拒绝删除 other-kikusub
  const unrelated = path.join(root, 'other-kikusub');
  fs.writeFileSync(unrelated, '#!/bin/sh\n');
  fs.symlinkSync(unrelated, cli.linkPath(home));
  assert.throws(() => cli.uninstall({ home, target }), /别的程序/);
});
