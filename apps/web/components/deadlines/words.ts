/** What each kind of return's reference number is called, and where it comes from (POST-B-328). */
import type { DeskKind } from "@/lib/api/returnsDesk";

export interface ReferenceWords {
  label: string; hint: string; site: string;
  /** The server refuses to record a statement without its number; for the others it is taken when there is one. */
  needed: boolean;
  example: string;
  /** What recording the filing shuts, where it shuts anything. */
  closes?: string;
}
const ARN: ReferenceWords = {
  label: "Acknowledgement number (ARN)", hint: "The number the GST portal gave. It can be left empty if you do not have it.", site: "the GST portal", needed: false,
  example: "GSTIN, acknowledgement number, date filed" };

export const REFERENCE_WORDS: Record<DeskKind, ReferenceWords> = {
  // A GSTR-1 reports sales only, so it leaves the period's purchase bills open until the GSTR-3B is filed (POST-A-963).
  gstr1: { ...ARN, closes: "It closes the period's sales documents." },
  gstr3b: { ...ARN, closes: "It closes the period's sales and purchase documents." },
  tds: { label: "Token number (PRN)", hint: "The number on the provisional receipt.", site: "the income-tax portal", needed: true,
    example: "TAN or client's name, form, token number, date filed" },
  mca: { label: "Service request number (SRN)", hint: "The number MCA21 gave. It can be left empty if you do not have it.", site: "MCA21", needed: false,
    example: "CIN or company's name, form, service request number, date filed" },
};
