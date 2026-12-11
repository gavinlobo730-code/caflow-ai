"use client";

/**
 * InvoiceWorkspaceLayout — the Sales-Invoice workspace SHELL (Batch 2).
 *
 * Layout only: breadcrumbs, a page header (title + status pill + unsaved hint), a
 * sticky action toolbar, the editor, and the summary BELOW the lines (POST-A-682, the owner's decision of 7-12-2026,
 * IST, the way QuickBooks lays a document out). The summary used to be a 320-pixel rail beside the editor on a laptop,
 * which narrowed the line table the CA types in; now the lines take the whole width and the summary is a full-width
 * row under them, the totals card on the right and anything else the editor supplies (what stands between a draft and
 * its issue, the latest activity) on the left. On a phone it is one column, the totals first. The toolbar stays sticky
 * at the top on a laptop and pinned to the bottom on a phone, so Save is always in view.
 *
 * It is presentational — the editor content, the Save & Issue/Send actions, and the
 * summary panel are supplied by the caller and evolve in later batches.
 */
import type { ReactNode } from "react";
import { PageHeader } from "@/components/ui/page-header";

export interface Crumb {
  label: string;
  href?: string;
}

export interface InvoiceWorkspaceLayoutProps {
  breadcrumbs: Crumb[];
  title: ReactNode;
  /** Small status pill (e.g. "Draft") shown beside the title. */
  statusPill?: ReactNode;
  /** Right-aligned hint under the header, e.g. "Unsaved changes". */
  dirtyHint?: ReactNode;
  /** Sticky toolbar content (actions). Optional in the shell. */
  toolbar?: ReactNode;
  /** The summary under the lines: its FIRST element (the totals card) sits on the right on a laptop. */
  summary?: ReactNode;
  children: ReactNode;
}

export function InvoiceWorkspaceLayout({
  breadcrumbs,
  title,
  statusPill,
  dirtyHint,
  toolbar,
  summary,
  children,
}: InvoiceWorkspaceLayoutProps) {
  return (
    <div className="max-w-screen-2xl mx-auto px-4 sm:px-6 pt-4 pb-24 lg:pt-5 lg:pb-6">
      {/* Breadcrumbs, title, status pill and unsaved hint — the one screen heading. */}
      <PageHeader
        breadcrumbs={breadcrumbs}
        title={title}
        meta={statusPill}
        actions={dirtyHint ? <div className="text-xs text-ps-hint">{dirtyHint}</div> : undefined}
        className="mb-3"
      />

      {/* Sticky toolbar (actions). On mobile it pins to the bottom of the viewport. */}
      {toolbar && (
        <div className="sticky top-0 z-20 hidden lg:flex items-center justify-end gap-2 bg-ps-bg/90 backdrop-blur border-b border-ps-border py-2 mb-4">
          {toolbar}
        </div>
      )}

      {/* Body: the editor at full width, then the summary row under the lines. */}
      <div className="flex flex-col gap-5">
        <div className="min-w-0">{children}</div>
        {summary && (
          <section aria-label="Summary" data-summary-below-the-lines
            className="grid gap-4 items-start lg:grid-cols-[minmax(0,1fr)_400px] lg:gap-5 lg:[&>*:first-child]:col-start-2 lg:[&>*:first-child]:row-start-1 lg:[&>*:first-child]:row-span-6">
            {summary}
          </section>
        )}
      </div>

      {/* Mobile sticky action bar */}
      {toolbar && (
        <div className="fixed bottom-0 inset-x-0 z-30 flex lg:hidden items-center justify-end gap-2 bg-white border-t border-ps-border px-4 py-2.5 shadow-[0_-2px_8px_rgba(0,0,0,0.04)]">
          {toolbar}
        </div>
      )}
    </div>
  );
}
