// Which authenticator app a code is asked from, when a person has more than one (POST-A-647).
//
// A person may add a second authenticator app (Settings, then Security, then Add another authenticator), for a second phone or as
// a spare. The sign-in page used to ask for the code of the FIRST app the sign-in service listed, and the fresh code before a
// sensitive action used the first verified one, so a person holding only the other app could not sign in or confirm: the code was
// right and was checked against the wrong app. Now, when there is more than one, the person chooses the app by the name they gave
// it, and the choice is remembered on this browser (a per-viewer convenience, not the person's work, so the browser is the right
// place). One app stays as it was: nothing is asked.
//
// The sign-in service's own list (`listFactors().totp`) holds verified apps only; an app listed under `all` that is not verified is
// half-added and can never answer a code, so it is never offered.

/** An authenticator as the sign-in service lists it. */
export interface ListedFactor {
  id: string;
  friendly_name?: string | null;
  status?: string | null;
  factor_type?: string | null;
}

/** An authenticator a code can be asked from, with the name a person reads. */
export interface Authenticator {
  id: string;
  name: string;
}

/** Where the choice is remembered on this browser. Holds a factor id, which says nothing to anyone without the account. */
export const REMEMBERED_AUTHENTICATOR_KEY = "practicesync.authenticator";

/** The verified authenticator apps, in the service's order, each by the name the person gave it. A name two apps share is told
 *  apart by number, and an app with no name is "Authenticator app 1", "2", in the order it is listed. */
export function verifiedAuthenticators(list: { totp?: ListedFactor[] | null } | null | undefined): Authenticator[] {
  const apps = (list?.totp ?? []).filter((f) => f && f.id && (f.status == null || f.status === "verified")
    && (f.factor_type == null || f.factor_type === "totp"));
  const named = apps.map((f, i) => ({ id: f.id, name: (f.friendly_name ?? "").trim() || `Authenticator app ${i + 1}` }));
  const seen = new Map<string, number>();
  for (const a of named) seen.set(a.name, (seen.get(a.name) ?? 0) + 1);
  const counter = new Map<string, number>();
  return named.map((a) => {
    if ((seen.get(a.name) ?? 0) < 2) return a;
    const n = (counter.get(a.name) ?? 0) + 1;
    counter.set(a.name, n);
    return { id: a.id, name: `${a.name} (${n})` };
  });
}

/** The app to ask first: the one remembered on this browser while it is still one of the person's verified apps, otherwise the
 *  first listed. `null` when the person has none. */
export function chosenAuthenticator(apps: readonly Authenticator[], remembered: string | null): string | null {
  if (apps.length === 0) return null;
  return apps.some((a) => a.id === remembered) ? remembered : apps[0].id;
}

type Store = Pick<Storage, "getItem" | "setItem">;

function browserStore(): Store | null {
  try {
    return typeof window !== "undefined" ? window.localStorage : null;
  } catch {
    return null; // a browser that refuses storage (a private window, a policy) simply remembers nothing
  }
}

/** The app remembered on this browser, or null. */
export function rememberedAuthenticator(store: Store | null = browserStore()): string | null {
  try {
    return store?.getItem(REMEMBERED_AUTHENTICATOR_KEY) ?? null;
  } catch {
    return null;
  }
}

/** Remember the app a code was just proved from, so the next sign-in on this browser asks for it first. */
export function rememberAuthenticator(id: string, store: Store | null = browserStore()): void {
  try {
    store?.setItem(REMEMBERED_AUTHENTICATOR_KEY, id);
  } catch {
    // Nothing to do: a browser that will not keep it asks for the first app next time, which is where it started.
  }
}
