// This function also runs in an isolated merchant frame.
export function storeDetailIds(text) {
  text ??= document.body?.innerText || '';
  const ids = new Set();
  const field = /(?:^|[^\p{L}\p{N}_])门店\s*id\s*[:：]?\s*([0-9]{1,128})(?![a-z0-9_.-])/giu;
  for (const match of text.matchAll(field)) ids.add(match[1]);
  return [...ids];
}
