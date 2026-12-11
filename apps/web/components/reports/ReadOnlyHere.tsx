"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { ReadOnlyView } from "@/lib/auth/AuthContext";

/**
 * A screen drawn inside Reports to be read (the owner's rule of 11-12-2026, IST: every report opens inside Reports, and is
 * approved, filed or worked in its own section). One line says where it is worked, with a link there, and everything under
 * it is in ReadOnlyView, so every write the screen asks permission for is hidden by the rule that already hides it.
 */
export function ReadOnlyHere({ before, link, href, children }: { before: string; link: string; href: string; children: ReactNode }) {
  return (
    <div className="space-y-4">
      <p className="rounded-lg border border-ps-border bg-ps-bg px-3 py-2 text-xs text-ps-label">
        Read only. {before}{" "}
        <Link href={href} className="text-link underline hover:text-link-hover">{link}</Link>.
      </p>
      <ReadOnlyView.Provider value={true}>{children}</ReadOnlyView.Provider>
    </div>
  );
}
