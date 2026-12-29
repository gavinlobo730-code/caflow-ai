import { useEffect, useRef } from "react";
import { useSearchParams } from "next/navigation";

/**
 * Opens a form that has no address of its own when the address asks for it with `new=1` (POST-A-139), which is how the letter keys start a receipt or a payment. The request is taken
 * out of the address at once, so a reload does not open the form again, and it is heard on a screen that is already open too.
 */
export function useAsksForNew(open: () => void): void {
  const asked = useSearchParams().get("new") === "1";
  const latest = useRef(open);
  useEffect(() => { latest.current = open; });
  useEffect(() => {
    if (!asked) return;
    const query = new URLSearchParams(window.location.search);
    query.delete("new");
    window.history.replaceState(null, "", `${window.location.pathname}${query.size ? `?${query}` : ""}`);
    latest.current();
  }, [asked]);
}
