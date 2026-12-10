"use client";

import { useEffect } from "react";
import { ErrorState } from "@/components/ui/states";
import { FrontDoor, type FrontDoorName } from "@/components/FrontDoor";
import { reportClientError } from "@/lib/monitoring";
import { PAGE_CODE_SENTENCE, isPageCodeFailure, mayReloadForPageCode } from "@/lib/async/stuckLoading";

/**
 * What a module segment renders when something below it throws.
 *
 * WHY THIS EXISTS. Until 16 September 2026 there was not one `error.tsx`,
 * `loading.tsx` or `global-error.tsx` anywhere in 160 routes. In the App
 * Router a render throw with no boundary unmounts to the root, so the plan's
 * containment promise for the redesign — "one PR per module; if something
 * breaks it is one module and one diff" — was false at runtime: a throw in a
 * converted module took the whole page, shell and navigation with it.
 *
 * It is also the half of the safety net the smoke walk cannot see on its own.
 * `scripts/smoke-walk.mjs` only asserted the body was non-empty, and an error
 * page has a body — so the walk reported green on exactly the failure a
 * boundary would have contained. THE MARKER BELOW IS THE INTERLOCK: the walk
 * looks for `data-module-error`, and a route that renders one FAILS the run
 * instead of passing it. Do not rename it without changing the walk; a test
 * pins the pair.
 *
 * A PAGE WHOSE OWN FILES FAIL TO LOAD RELOADS ONCE BY ITSELF AND THEN SAYS SO (POST-A-491). A tab opened before the site
 * was last published asks for page files that no longer exist, and what it throws is not a fault in the page: a fresh
 * load is the cure. The reload happens once a minute at most (`lib/async/stuckLoading.ts`), so a page that keeps failing
 * is not reloaded in a loop; the second time the screen says what happened and offers Reload. A render error in the
 * page's own logic is never treated this way.
 *
 * THE DIGEST IS SHOWN ON PURPOSE. A static export has no server log a CA can
 * be asked to check, and React replaces a production error message with a
 * hash. Printing it is the only way a user can tell us WHICH failure they hit;
 * the message itself is deliberately not rendered, since it can carry a query
 * shape or an id and this screen may be over a client's shoulder.
 */
/** This tab's session storage, or null where the browser refuses it (a private window, blocked site data). */
function browserMemory(): Storage | null {
  try { return window.sessionStorage; } catch { return null; }
}

export default function ModuleErrorBoundary({
  error,
  reset,
  moduleName,
  frontDoor = false,
  frontDoorName,
}: {
  error: Error & { digest?: string };
  reset: () => void;
  moduleName?: string;
  /** A signed-out page (sign-in, sign-up, the invitation, the portals, the engagement letter): drawn as a front door
   *  (POST-A-446), and it does not tell the person to "use the navigation", because a signed-out page has none. */
  frontDoor?: boolean;
  /** The name the tree's own pages show above the card ("PracticeSync" on the portals'); the staff name otherwise. */
  frontDoorName?: FrontDoorName;
}) {
  const pageCode = isPageCodeFailure(error);

  useEffect(() => {
    // The browser console is where the smoke walk and a developer both look.
    // console.error is what `pageerror`/`console` handlers in the walk record.
    console.error(`[module error]${moduleName ? ` ${moduleName}:` : ""}`, error);
    // A boundary CATCHES the throw, so the SDK's global handler never sees it: without this line every
    // render crash in the product would show the CA this screen and tell nobody (ops-09). The report
    // is scrubbed before it leaves (lib/monitoring/scrub.ts) and is a no-op with no DSN built in.
    reportClientError(error, moduleName || "page");
  }, [error, moduleName]);

  useEffect(() => {
    if (pageCode && mayReloadForPageCode(browserMemory(), Date.now())) window.location.reload();
  }, [pageCode]);

  const message = pageCode
    ? PAGE_CODE_SENTENCE + (error.digest ? ` Reference: ${error.digest}` : "")
    : null;
  const retry = pageCode ? () => window.location.reload() : reset;

  if (frontDoor) {
    return (
      <div data-module-error={moduleName || "unknown"}>
        <FrontDoor width="wide" name={frontDoorName}>
          <ErrorState
            title="This page could not be displayed"
            message={
              message ??
              ("Press Try again, or reload the page. If it keeps happening, quote the reference below." +
                (error.digest ? ` Reference: ${error.digest}` : ""))
            }
            onRetry={retry}
          />
        </FrontDoor>
      </div>
    );
  }

  return (
    <div
      data-module-error={moduleName || "unknown"}
      className="flex min-h-[60vh] items-center justify-center p-4 sm:p-6"
    >
      <div className="w-full max-w-md">
        <ErrorState
          title={
            moduleName
              ? `${moduleName} could not be displayed`
              : "This page could not be displayed"
          }
          message={
            message ??
            ("The rest of the application is still working — use the navigation to " +
              "carry on. If it keeps happening, quote the reference below." +
              (error.digest ? ` Reference: ${error.digest}` : ""))
          }
          onRetry={retry}
        />
      </div>
    </div>
  );
}
