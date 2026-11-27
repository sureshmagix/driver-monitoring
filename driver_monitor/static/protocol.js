export const VERSION = 1;
export const HEADER = 16;
export const MAX_JPEG = 1500000;
export const STALE = 1250;

export function browserPacket(id, stamp, jpeg) {
  const buffer = new ArrayBuffer(HEADER);
  const view = new DataView(buffer);
  view.setUint32(0, 0x444d4931);
  view.setUint32(4, id);
  view.setFloat64(8, stamp);
  return new Blob([buffer, jpeg], {type: 'application/octet-stream'});
}

export function previewPacket(buffer) {
  if (!(buffer instanceof ArrayBuffer) || buffer.byteLength <= HEADER || buffer.byteLength > HEADER + MAX_JPEG) return null;
  const view = new DataView(buffer);
  const id = view.getUint32(4);
  if (view.getUint32(0) !== 0x444d5031 || !id) return null;
  return {id, image: new Blob([buffer.slice(HEADER)], {type: 'image/jpeg'})};
}

export function matchingResult(result, frameId, sessionId, age, sourceIsRtsp) {
  return result && result.session === sessionId && age <= STALE && (!sourceIsRtsp || result.frame === frameId);
}
