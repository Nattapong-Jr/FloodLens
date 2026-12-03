const {test} = require('node:test');
const assert = require('node:assert/strict');
const {duration} = require('../web/summary.js');

test('durations read naturally in Thai', () => {
  assert.equal(duration(null), '—');
  assert.equal(duration(undefined), '—');
  assert.equal(duration(12.4), '12 นาที');
  assert.equal(duration(90), '1.5 ชม.');
  assert.equal(duration(47 * 60), '47.0 ชม.');
  assert.equal(duration(3 * 1440), '3.0 วัน');
});
