/**
 * What a half-typed journal entry keeps in the tab, and how it comes back
 * (frontend_ux-23). Pure — no React, no storage — so the rules are tested by
 * plain `node --test`; `lib/drafts/unsentDraft.ts` stores it and
 * `components/journal/JournalEditor.tsx` offers it.
 *
 * RAW FIELDS ONLY. The draft is the five header fields, the supporting documents
 * and, per line, the account picked and the two amounts AS TYPED (a string —
 * `"12."` is on its way to being an amount and `"0.00"` is not text that fails
 * to parse). Not kept: the totals, the balanced verdict, the account's name or
 * code, anything the server returned. All of that is recomputed from the
 * fields, and what the server trusts on save is what the request carries — so a
 * draft edited by hand can only put text in a box the CA is about to read.
 */
import { keptDocumentOf, type KeptDocument } from "../documents/keptDocuments.ts";
import { readField } from "../drafts/unsentDraft.ts";

export interface JournalDraftLine {
  account_id: string;
  debit: string;
  credit: string;
  narration: string;
  /** Whom the line is for and what it settles, by id, and the department it was saved with. Empty where there is none. */
  party_id: string;
  settles_id: string;
  cost_centre_id: string;
}

export interface JournalDraftFields {
  entryDate: string;
  entryType: string;
  referenceNo: string;
  narration: string;
  lines: JournalDraftLine[];
  attachments: KeptDocument[];
}

/** A voucher with more lines than this is not one being typed by hand. */
export const MAX_DRAFT_LINES = 200;
export const MAX_DRAFT_ATTACHMENTS = 20;

function lineOf(raw: unknown): JournalDraftLine | null {
  const r = readField.record(raw);
  if (!r) return null;
  const account_id = readField.string(r.account_id, 100);
  const debit = readField.string(r.debit, 40);
  const credit = readField.string(r.credit, 40);
  const narration = readField.string(r.narration, 500);
  // A draft kept before a line could name anybody has none of the three.
  const party_id = readField.string(r.party_id ?? "", 100);
  const settles_id = readField.string(r.settles_id ?? "", 100);
  const cost_centre_id = readField.string(r.cost_centre_id ?? "", 100);
  if (account_id === undefined || debit === undefined || credit === undefined || narration === undefined
      || party_id === undefined || settles_id === undefined || cost_centre_id === undefined) {
    return null;
  }
  return { account_id, debit, credit, narration, party_id, settles_id, cost_centre_id };
}

/** Rebuild a draft from whatever JSON came back, or `null`. A single bad line
 *  discards the whole draft rather than quietly dropping a leg of the voucher:
 *  an entry restored with a line missing is one the CA might post without
 *  noticing, and "balanced" would still read true if the missing leg were the
 *  balancing one. */
export function validateJournalDraft(raw: unknown): JournalDraftFields | null {
  const r = readField.record(raw);
  if (!r) return null;
  const entryDate = readField.string(r.entryDate, 20);
  const entryType = readField.string(r.entryType, 40);
  const referenceNo = readField.string(r.referenceNo, 200);
  const narration = readField.string(r.narration, 2_000);
  const rawLines = readField.list(r.lines, MAX_DRAFT_LINES);
  const rawAttachments = readField.list(r.attachments, MAX_DRAFT_ATTACHMENTS);
  if (entryDate === undefined || entryType === undefined || referenceNo === undefined ||
      narration === undefined || !rawLines || !rawAttachments) return null;

  const lines: JournalDraftLine[] = [];
  for (const l of rawLines) {
    const line = lineOf(l);
    if (!line) return null;
    lines.push(line);
  }
  const attachments: KeptDocument[] = [];
  for (const a of rawAttachments) {
    const kept = keptDocumentOf(a);
    if (!kept) return null;
    attachments.push(kept);
  }
  return { entryDate, entryType, referenceNo, narration, lines, attachments };
}

/** What a restore puts into the form, checked against what this client's chart
 *  holds NOW. An account that has since been deactivated or deleted is not
 *  left selected — the picker would show it blank while the state still
 *  carried the id, and the server would refuse the post with an id the CA
 *  cannot see. The line stays, with its amounts, and the CA picks again. */
export function applyJournalDraft(
  draft: JournalDraftFields,
  accountIds: ReadonlySet<string>,
  entryTypes: readonly string[],
): { fields: JournalDraftFields; accountsDropped: number } {
  let accountsDropped = 0;
  const lines = draft.lines.map((l) => {
    if (l.account_id && !accountIds.has(l.account_id)) {
      accountsDropped++;
      return { ...l, account_id: "", party_id: "", settles_id: "" };
    }
    return l;
  });
  return {
    fields: {
      ...draft,
      entryType: entryTypes.includes(draft.entryType) ? draft.entryType : (entryTypes[0] ?? draft.entryType),
      lines,
    },
    accountsDropped,
  };
}
