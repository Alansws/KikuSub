/**
 * 导入页批量绑封面的纯函数（`lib/mediaCoverApi.ts`）。
 *
 * `audioSiblings` 决定「应用此封面到同目录音频」会碰到哪些文件——碰错就会把
 * 同目录的视频工程画面换成一张图，用户会以为软件坏了，所以边界必须锁死。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { audioSiblings, baseName } from '../renderer/src/lib/mediaCoverApi.ts';

test('只挑同目录的音频兄弟，排除自己与视频', () => {
  const all = [
    '/a/WAV/TRACK1.wav',
    '/a/WAV/TRACK2.wav',
    '/a/WAV/TRACK3.flac',
    '/a/WAV/bonus.mp4',
    '/a/WAV/cover.png',
    '/a/OTHER/TRACK9.wav',
    '/a/WAV/notes.txt',
  ];
  assert.deepEqual(audioSiblings('/a/WAV/TRACK1.wav', all), [
    '/a/WAV/TRACK2.wav',
    '/a/WAV/TRACK3.flac',
  ]);
});

test('自己不是音频时返回空（视频 / 图片不参与同目录铺封面）', () => {
  const all = ['/a/x.mp4', '/a/y.wav'];
  assert.deepEqual(audioSiblings('/a/x.mp4', all), []);
  assert.deepEqual(audioSiblings('/a/cover.png', all), []);
});

test('同目录前缀相似但不同目录不算兄弟', () => {
  const all = ['/a/WAV/1.wav', '/a/WAV2/2.wav', '/a/WAV-extra/3.wav'];
  assert.deepEqual(audioSiblings('/a/WAV/1.wav', all), []);
});

test('去重且排序稳定', () => {
  const all = ['/a/2.wav', '/a/1.wav', '/a/2.wav', '/a/1.wav'];
  assert.deepEqual(audioSiblings('/a/3.wav', all), ['/a/1.wav', '/a/2.wav']);
});

test('没有目录分隔符时安全返回空', () => {
  assert.deepEqual(audioSiblings('lonely.wav', ['other.wav']), []);
});

test('baseName 取文件名', () => {
  assert.equal(baseName('/a/WAV/TRACK2.wav'), 'TRACK2.wav');
  assert.equal(baseName('TRACK2.wav'), 'TRACK2.wav');
});

test('混合 NFD / NFC 日语路径在 audioSiblings 下正确识别兄弟、去重且保留原串', () => {
  const nfdTarget = `/a/WAV/${'2.レベルドレイン.wav'.normalize('NFD')}`;
  const nfcTarget = `/a/WAV/${'2.レベルドレイン.wav'.normalize('NFC')}`;
  const nfdSib = `/a/WAV/${'3.ぱふぱふ.mp3'.normalize('NFD')}`;
  const nfcSib = `/a/WAV/${'3.ぱふぱふ.mp3'.normalize('NFC')}`;
  const otherNfc = `/a/WAV/${'4.オナサポ.wav'.normalize('NFC')}`;

  const result = audioSiblings(nfdTarget, [nfcTarget, nfdSib, nfcSib, otherNfc]);
  assert.deepEqual(result, [nfdSib, otherNfc].sort());
});

test('Downloads / Desktop / 下载 等通用目录下的音频返回空数组', () => {
  assert.deepEqual(audioSiblings('/Users/u/Downloads/1.wav', ['/Users/u/Downloads/2.wav']), []);
  assert.deepEqual(audioSiblings('/Users/u/Desktop/1.wav', ['/Users/u/Desktop/2.wav']), []);
  assert.deepEqual(audioSiblings('/Users/u/下载/1.wav', ['/Users/u/下载/2.wav']), []);
});
