/**
 * "This tab has just changed something": said once, by the three functions every request to our API goes through, and heard by whoever keeps a copy of an
 * answer (POST-A-124).
 *
 * WHY. A list painted from the last answer must never be painted from before the person's own change. Each cached family used to be forgotten by its own
 * writers, named one by one, which is why a list with many writers (invoices, bills, tasks, deadlines: an issue, a receipt, an import, a cancellation,
 * a recurring run) could not be cached at all. A request that is not a GET is the one thing they have in common, so it is what is announced.
 *
 * WHAT IT DOES NOT KNOW. Whether the request changed anything: a preview sent as a POST, and a write that was refused, are announced too. Forgetting a list
 * costs one fresh read; keeping one costs a wrong screen. Another person's change is not announced here: it is caught by the real read that always follows.
 *
 * It holds no cache and imports none, so the request layer still knows nothing of caching.
 */
type Listener = () => void;
const listeners = new Set<Listener>();

export function onAnyWrite(listener: Listener): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** The report that this sign-in is still open, sent every few minutes, changes nothing a list shows. */
const CHANGES_NO_LIST = /\/api\/identity\/session-seen$/;

/** Called when a request has ended, however it ended: a write that failed on the way back may still have landed. */
export function announceRequest(method: string | undefined, url: string): void {
  const verb = (method ?? "GET").toUpperCase();
  if (verb === "GET" || verb === "HEAD" || verb === "OPTIONS" || CHANGES_NO_LIST.test(url)) return;
  for (const l of Array.from(listeners)) l();
}
