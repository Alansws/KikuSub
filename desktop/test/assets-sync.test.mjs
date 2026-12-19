import assert from 'node:assert/strict';
import test from 'node:test';

import {
  assetDomainForView,
  diffAssetVersions,
  normalizeAssetDomain,
  shouldRunCooldown,
} from '../renderer/src/lib/assetsSyncHelpers.ts';

test('normalizeAssetDomain 只接受四个合法全局资产域', () => {
  assert.equal(normalizeAssetDomain('lexicon'), 'lexicon');
  assert.equal(normalizeAssetDomain(' style '), 'style');
  assert.equal(normalizeAssetDomain('prompts'), 'prompts');
  assert.equal(normalizeAssetDomain('glossary_global'), 'glossary_global');
  assert.equal(normalizeAssetDomain('glossary'), null);
  assert.equal(normalizeAssetDomain(''), null);
  assert.equal(normalizeAssetDomain(null), null);
  assert.equal(normalizeAssetDomain(123), null);
});

test('assetDomainForView 正确映射四个资产视图', () => {
  assert.equal(assetDomainForView('lexicon'), 'lexicon');
  assert.equal(assetDomainForView('style'), 'style');
  assert.equal(assetDomainForView('prompts'), 'prompts');
  assert.equal(assetDomainForView('glossary'), 'glossary_global');
  assert.equal(assetDomainForView('review'), null);
  assert.equal(assetDomainForView('translate'), null);
});

test('diffAssetVersions 首次记录基线返回空数组，后续仅返回变动域', () => {
  const v1 = {
    lexicon: '1:100:20',
    style: '2:100:30',
    prompts: '3:100:40',
    glossary_global: 'missing',
  };
  assert.deepEqual(diffAssetVersions(null, v1), []);
  assert.deepEqual(diffAssetVersions(v1, { ...v1 }), []);
  assert.deepEqual(
    diffAssetVersions(v1, { ...v1, lexicon: '1:200:25' }),
    ['lexicon'],
  );
  assert.deepEqual(
    diffAssetVersions(v1, {
      ...v1,
      style: '2:300:35',
      glossary_global: '4:400:10',
    }),
    ['style', 'glossary_global'],
  );
});

test('shouldRunCooldown 正确判断冷却时间', () => {
  assert.equal(shouldRunCooldown(0, 1000, 2000), true);
  assert.equal(shouldRunCooldown(1000, 2500, 2000), false);
  assert.equal(shouldRunCooldown(1000, 3000, 2000), true);
  assert.equal(shouldRunCooldown(1000, 1001, 0), true);
});
