// The one spelling of a yes that his passkey signs, byte for byte what hub/owneryes.py `signed_text` writes
// (tests/test_owneryes.py compares them). No imports, so the test can load it alone.

/** @param {{items: {url: string, changes: string, head: string, title: string, says: string, pick: string, pick_why: string,
 *   area: string, review: string}[], at: number, nonce: string}} yes */
export const signedText = (yes) => JSON.stringify(['beacon-owner-yes-1', yes.at, yes.nonce,
  yes.items.map((i) => [i.url, i.changes, i.head, i.title, i.says, i.pick, i.pick_why, i.area, i.review])]);
