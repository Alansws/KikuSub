'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const MAIN_CJS = path.join(__dirname, '..', 'main', 'main.cjs');

test('P2-9: modelsPresent 与 findTool 不再静默吞掉 EACCES/EPERM 权限错误', () => {
  const src = fs.readFileSync(MAIN_CJS, 'utf8');
  assert.match(src, /function isPermissionError\(err\)/);
  assert.match(src, /err\.code === 'EACCES' \|\| err\.code === 'EPERM'/);
  assert.match(src, /modelsPresent: 无权限访问/);
  assert.match(src, /findTool\(\$\{name\}\): 无权限访问/);
});
