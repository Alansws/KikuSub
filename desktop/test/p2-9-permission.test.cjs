'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

const { findToolInDirs, isPermissionError, modelsPresent } = require('../main/files.cjs');

const MAIN_CJS = path.join(__dirname, '..', 'main', 'main.cjs');
const IS_ROOT = typeof process.getuid === 'function' && process.getuid() === 0;

function withTempDir(fn) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-p2-9-'));
  const locked = [];
  const trackLocked = (dir) => locked.push(dir);
  try {
    return fn(root, trackLocked);
  } finally {
    for (const dir of locked) {
      try {
        fs.chmodSync(dir, 0o755);
      } catch {
        // ignore cleanup chmod failures
      }
    }
    fs.rmSync(root, { recursive: true, force: true });
  }
}

test('P2-9: isPermissionError 仅识别 EACCES 与 EPERM', () => {
  assert.equal(isPermissionError({ code: 'EACCES' }), true);
  assert.equal(isPermissionError({ code: 'EPERM' }), true);
  assert.equal(isPermissionError({ code: 'ENOENT' }), false);
  assert.equal(isPermissionError(null), false);
});

test('P2-9: modelsPresent 在无权限目录下触发 EACCES 回调并返回 false', { skip: IS_ROOT }, () => {
  withTempDir((root, trackLocked) => {
    const lockedDir = path.join(root, 'models-locked');
    fs.mkdirSync(lockedDir);
    fs.chmodSync(lockedDir, 0o000);
    trackLocked(lockedDir);

    const events = [];
    const found = modelsPresent(lockedDir, (target, err) => {
      events.push({ target, code: err.code });
    });

    assert.equal(found, false);
    assert.ok(events.length >= 1, `expected at least 1 EACCES callback, got ${events.length}`);
    assert.equal(events.length, 2);
    assert.ok(events.every((e) => e.code === 'EACCES'));
  });
});

test('P2-9: findToolInDirs 遇到无权限目录时告警并继续回退命中可用目录', { skip: IS_ROOT }, () => {
  withTempDir((root, trackLocked) => {
    const lockedBinDir = path.join(root, 'bin-locked');
    const validBinDir = path.join(root, 'bin-valid');
    fs.mkdirSync(lockedBinDir);
    fs.mkdirSync(validBinDir);
    const expected = path.join(validBinDir, 'ffmpeg');
    fs.writeFileSync(expected, '');
    fs.chmodSync(lockedBinDir, 0o000);
    trackLocked(lockedBinDir);

    const events = [];
    const found = findToolInDirs('ffmpeg', [lockedBinDir, validBinDir], (candidate, err) => {
      events.push({ candidate, code: err.code });
    });

    assert.equal(found, expected);
    assert.equal(events.length, 1);
    assert.equal(events[0].candidate, path.join(lockedBinDir, 'ffmpeg'));
    assert.equal(events[0].code, 'EACCES');
  });
});

test('P2-9: ENOENT 不误报权限错误', () => {
  withTempDir((root) => {
    const missing = path.join(root, 'does-not-exist');
    const events = [];
    const onPerm = (target, err) => events.push({ target, code: err.code });

    assert.equal(modelsPresent(missing, onPerm), false);
    assert.equal(findToolInDirs('ffmpeg', [missing], onPerm), null);
    assert.equal(events.length, 0);
  });
});

test('P2-9: modelsPresent 正确识别 Whisper 与 Qwen 模型文件', () => {
  withTempDir((root) => {
    const whisperRoot = path.join(root, 'whisper');
    fs.mkdirSync(path.join(whisperRoot, 'anime-whisper'), { recursive: true });
    fs.writeFileSync(path.join(whisperRoot, 'anime-whisper', 'model.safetensors'), 'ok');
    assert.equal(modelsPresent(whisperRoot), true);

    const qwenRoot = path.join(root, 'qwen');
    fs.mkdirSync(path.join(qwenRoot, 'qwen3-asr-ja-anime'), { recursive: true });
    fs.writeFileSync(path.join(qwenRoot, 'qwen3-asr-ja-anime', 'config.json'), '{}');
    fs.writeFileSync(path.join(qwenRoot, 'qwen3-asr-ja-anime', 'model.safetensors'), 'ok');
    assert.equal(modelsPresent(qwenRoot), true);
  });
});

test('P2-9: main.cjs 将 modelsPresent 与 findTool 的权限回调接入 mainLog', () => {
  const src = fs.readFileSync(MAIN_CJS, 'utf8');
  assert.match(src, /modelsPresent:\s*modelsPresentInDir/);
  assert.match(src, /findToolInDirs/);
  assert.match(src, /modelsPresentInDir\(dir,\s*\(target,\s*err\)\s*=>\s*\{\s*mainLog\('warn', `modelsPresent: 无权限访问 \$\{target\} \(\$\{err\.code\}\)`\)/);
  assert.match(src, /findToolInDirs\(name,\s*augmentedPath\(\)\.split\(':'\),\s*\(candidate,\s*err\)\s*=>\s*\{\s*mainLog\('warn', `findTool\(\$\{name\}\): 无权限访问 \$\{candidate\} \(\$\{err\.code\}\)`\)/);
});
