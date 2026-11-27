import {test} from 'node:test';
import assert from 'node:assert/strict';
import {browserPacket, matchingResult, previewPacket, STALE} from '../driver_monitor/static/protocol.js';

test('binary browser frame includes ID, source timestamp and JPEG', async () => {
  const view = new DataView(await browserPacket(4, 1.25, new Blob([Uint8Array.of(0xff, 0xd8)])).arrayBuffer());
  assert.equal(view.getUint32(0), 0x444d4931);
  assert.equal(view.getUint32(4), 4);
  assert.equal(view.getFloat64(8), 1.25);
  assert.equal(view.getUint16(16), 0xffd8);
});

test('RTSP preview rejects malformed headers and pairs only current nonstale results', async () => {
  const buffer = new ArrayBuffer(20);
  const header = new DataView(buffer);
  header.setUint32(4, 7);
  assert.equal(previewPacket(buffer), null);
  header.setUint32(0, 0x444d5031);
  assert.equal(previewPacket(buffer).id, 7);
  const result = {session:'s', frame:7};
  assert.ok(matchingResult(result, 7, 's', 200, true));
  assert.ok(!matchingResult(result, 8, 's', 200, true));
  assert.ok(!matchingResult(result, 7, 'other', 200, true));
  assert.ok(!matchingResult(result, 7, 's', STALE + 1, true));
  assert.ok(matchingResult(result, 8, 's', 200, false));
});
