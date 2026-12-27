const assert = require('node:assert/strict');
const test = require('node:test');
const {createLatestPreviewQueue} = require('../preview-queue.js');

test('quick filter changes serialize requests and show only the final preview', async () => {
  const pending = [];
  const started = [];
  const shown = [];
  const errors = [];
  const enqueue = createLatestPreviewQueue(
    value => {
      started.push(value);
      return new Promise((resolve, reject) => pending.push({resolve, reject}));
    },
    value => shown.push(value),
    error => errors.push(error.message)
  );
  const completion = enqueue('highlights');
  enqueue('deaths');
  enqueue('kills-and-deaths');
  assert.deepEqual(started, ['highlights']);

  pending[0].resolve('stale preview');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(shown, []);
  assert.deepEqual(started, ['highlights', 'kills-and-deaths']);

  pending[1].resolve('the latest preview');
  await completion;
  assert.deepEqual(shown, ['the latest preview']);
  assert.deepEqual(errors, []);
});

test('stale failures do not overwrite newer results and latest errors are reported', async () => {
  const pending = [];
  const shown = [];
  const errors = [];
  const enqueue = createLatestPreviewQueue(
    value => new Promise((resolve, reject) => pending.push({value, resolve, reject})),
    value => shown.push(value),
    error => errors.push(error.message)
  );
  const completion = enqueue('old');
  enqueue('latest');
  pending[0].reject(new Error('stale error'));
  await new Promise(resolve => setImmediate(resolve));
  pending[1].reject(new Error('latest error'));
  await completion;

  assert.deepEqual(errors, ['latest error']);
  assert.deepEqual(shown, []);
  const retry = enqueue('retry');
  pending[2].resolve('retry result');
  await retry;
  assert.deepEqual(shown, ['retry result']);
});
