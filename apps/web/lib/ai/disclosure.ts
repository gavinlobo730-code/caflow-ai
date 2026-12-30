import { PRODUCT_NAME } from "../brand.ts";
/**
 * What a screen tells the CA before it sends content to an AI service (PRE-A-006, POST-A-641).
 *
 * Every screen a CA uses to send a document or a question to a model says so in its visible text, before the button: that the
 * content leaves India, and what the service's own terms say happens to it there. A CA uploading a client's bill is entitled to
 * know that before pressing the button, and to be able to say so to the client.
 *
 * NO SCREEN A CA WORKS IN NAMES THE PROVIDER (the owner's decision of the night of 6 to 7 December 2026, IST, which reverses the
 * rule of 16-11-2026, POST-A-448, that the provider stays named on the AI screens). The providers stay named where a person looks
 * to learn who processes their data (the footer's privacy summary) and where the owner sees which provider account needs
 * attention (Settings > AI status). `providers` below still lists which service each screen's content goes to, because that is a
 * fact about the backend the Python side holds to the code (apps/api/tests/test_the_ai_disclosure_names_the_providers_the_code_calls.py),
 * and it decides which of the assurances below the sentence must carry.
 *
 * THE ASSURANCES ARE THE PROVIDERS' OWN TERMS, READ ON 9-12-2026 (IST) and stored under docs/compliance/sources/ai-providers/ (the *-read-2026-12-09 files):
 * the text service's account has zero data retention switched on (recorded on 16-11-2026, docs/compliance/06 section 8), under
 * which the provider keeps no input or output, not even its 30-day reliability and abuse logs; the image service's account is on
 * paid terms, under which the provider does not use prompts or responses to improve its products and logs them for a limited
 * period only to detect misuse and for disclosures the law requires (and may cache them in any country, which "outside India"
 * covers). Each sentence carries the clause of every service it lists, word for word from `PROVIDER_TERMS`, and no other claim
 * about training, retention or security: the test beside this file holds both.
 *
 * WHAT IT SAYS ABOUT IDENTIFIERS follows domain/ai/redaction: anything shaped like a PAN or a GSTIN is replaced before a chat
 * request leaves, a name is NOT, and a document reader is exempt by name because the supplier's GSTIN is printed on the
 * invoice being read.
 *
 * Each entry is written as `providers: [...]` and `sentence: "<one string literal>"` on purpose: the Python guard reads this file
 * with a regular expression, so the sentence stays a single literal and is never concatenated.
 */

export type AiProvider = "groq" | "gemini";

/** The providers' names, for the two places a person is shown them (the footer's privacy summary and Settings > AI status), never
 *  a send-time notice. The keys are the provider ids the backend uses (`domain/ai/gateway`; `lib/api` AiProviderName). */
export const AI_PROVIDER_NAMES: Record<AiProvider, string> = {
  groq: "Groq",
  gemini: "Google Gemini",
};

/** What each service's own terms say happens to what it is sent, as a clause the sentences carry word for word (POST-A-641). Read
 *  from the providers' pages on 9-12-2026 (IST); the stored copies are under docs/compliance/sources/ai-providers/. */
export const PROVIDER_TERMS: Record<AiProvider, string> = {
  groq: "does not store what it is sent",
  gemini: "does not use what it is sent to improve its products, and keeps it only for a limited time, to detect misuse or where the law requires",
};

export type AiDisclosureSurface =
  | "invoice_extraction"
  | "statement_scan"
  | "notice_extraction"
  | "assistant"
  | "copilot"
  | "guide"
  | "workflow";

export interface AiDisclosureEntry {
  /** Every provider the backend behind this screen can send the content to. */
  providers: readonly AiProvider[];
  /** What the CA reads before sending. A single string literal. */
  sentence: string;
}

/** The one line a chat screen shows under its box (the owner's request of 12-12-2026, IST: the full notice was too long to read
 *  every time). It still says, before the click, that the question leaves India and what the service's terms say, word for word,
 *  and the full sentence is one tap away under Details. Only the two chat screens, which a CA uses all day, use it; a screen that
 *  sends a document keeps its full sentence in view. Kept apart from AI_DISCLOSURES so each entry there stays the shape the
 *  Python guard reads. */
export const AI_DISCLOSURE_SHORT: Partial<Record<AiDisclosureSurface, string>> = {
  copilot: "Sent to an AI service outside India that does not store what it is sent; client names, PANs and GSTINs are replaced first.",
  assistant: "Sent to an AI service outside India that does not store what it is sent, with this client's outstanding work and, if you may see the books, their totals for the year; PANs and GSTINs are replaced first.",
};

export const AI_DISCLOSURES: Record<AiDisclosureSurface, AiDisclosureEntry> = {
  // routers/document_intelligence_v1.py: a PDF with a text layer is read by Groq as text;
  // a photo, or a PDF with no text layer (up to three pages), is read by Google Gemini as images.
  invoice_extraction: {
    providers: ["groq", "gemini"],
    sentence: "Extract sends the file to an AI service outside India, with what is on the invoice, supplier GSTIN, names and amounts included. A PDF with readable text goes as text, to a service that does not store what it is sent. A photo, or a scanned PDF of up to three pages, goes as images, to a service that does not use what it is sent to improve its products, and keeps it only for a limited time, to detect misuse or where the law requires.",
  },

  // routers/banking.py with services/statement_vision.py: only when the box is ticked AND the
  // file is a photo or a PDF with no text layer; each page goes to Google Gemini as an image.
  statement_scan: {
    providers: ["gemini"],
    sentence: "Ticking this sends each page, as an image, to an AI service outside India that does not use what it is sent to improve its products, and keeps it only for a limited time, to detect misuse or where the law requires. The account number and every name on the statement go with it. It applies only to a photo or to a PDF with no readable text: a CSV, an Excel file or a PDF with readable text is not sent.",
  },

  // routers/document_intelligence_v2.py: the pasted text is sent as written (redact=False).
  notice_extraction: {
    providers: ["groq"],
    sentence: "Extract sends the text you paste to an AI service outside India that does not store what it is sent. PANs and GSTINs in it are sent as written.",
  },

  // routers/assistant.py: the question, the conversation so far and, when a client is chosen, the
  // figures the hub computes for it (no name) go to Groq, with PAN and GSTIN shapes replaced.
  assistant: {
    providers: ["groq"],
    sentence: "Your questions and this conversation are sent to an AI service outside India that does not store what it is sent. Anything shaped like a PAN or a GSTIN is replaced before it is sent; names and amounts you type are sent as written.",
  },

  // domain/ai_copilot_service.py: the CA's messages, counts from the practice's own records and the CA's own open tasks go to
  // Groq; a client's name in any of them is replaced by a placeholder first (domain/ai/my_tasks.py, POST-A-677).
  copilot: {
    providers: ["groq"],
    sentence: "Your messages, counts from your practice's own records and your own open tasks are sent to an AI service outside India that does not store what it is sent. A client's name, in what you type or in a task, is replaced by a placeholder before it is sent. Anything shaped like a PAN or a GSTIN is replaced too; any other name you type is sent as written.",
  },

  // routers/guide.py: the question and the names of the product's own screens go to Groq, which answers with screen ids only.
  guide: {
    providers: ["groq"],
    sentence: `Your question is sent to an AI service outside India that does not store what it is sent, with the names of ${PRODUCT_NAME}'s screens and nothing from your records. Anything shaped like a PAN or a GSTIN is replaced before it is sent; a name you type is sent as written.`,
  },

  // services/workflow_ai_steps.py: the firm's own words for a message, the text of a document or the client's portal messages go to Groq; a bill is read by
  // routers/document_intelligence_v1, which sends a photo or a scan to Google Gemini as images. It happens on every run, with no click of its own.
  workflow: {
    providers: ["groq", "gemini"],
    sentence: "Each run sends what an AI step works on (your words for a message, a document's text or the client's messages) to an AI service outside India that does not store what it is sent. PANs and GSTINs in a bill or a notice go as written. A photo or a scanned bill goes as images, to a service that does not use what it is sent to improve its products, and keeps it only for a limited time, to detect misuse or where the law requires.",
  },
};
