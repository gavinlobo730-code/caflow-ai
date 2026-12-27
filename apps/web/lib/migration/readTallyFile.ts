/**
 * Read the XML file TallyPrime exported, as text (POST-A-930).
 *
 * TallyPrime writes UTF-16. `File.text()` and a FileReader's default both read every file as UTF-8, which turns such a file into its own letters
 * with a NUL after each, and nothing downstream can make sense of it. The encoding is read off the first bytes: the byte-order mark where there is
 * one, and where there is none, which half of each pair is empty. Anything else is UTF-8, and a file that is not valid UTF-8 is refused in words,
 * never read with its characters replaced.
 */
export class TallyFileError extends Error {}

type Encoding = "utf-16le" | "utf-16be" | "utf-8";

export function encodingOf(bytes: Uint8Array): Encoding {
  const [a, b, c, d] = bytes;
  if (a === 0xff && b === 0xfe) return "utf-16le";
  if (a === 0xfe && b === 0xff) return "utf-16be";
  if (bytes.length >= 4 && a !== 0 && b === 0 && c !== 0 && d === 0) return "utf-16le";
  if (bytes.length >= 4 && a === 0 && b !== 0 && c === 0 && d !== 0) return "utf-16be";
  return "utf-8";
}

/** The most the server takes in one request, with room for what the text grows by on the way. */
const MOST_CHARACTERS = 28_000_000;

export function textOfTallyFile(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  if (bytes.length === 0) throw new TallyFileError("That file is empty. Export it from Tally again and choose it here.");
  let text: string;
  try {
    text = new TextDecoder(encodingOf(bytes), { fatal: true }).decode(bytes);
  } catch {
    throw new TallyFileError("That file is not text this can read. Choose the XML file Tally exported, not a backup or an Excel file.");
  }
  if (text.length > MOST_CHARACTERS) {
    throw new TallyFileError("That file is larger than can be sent at once. Export the masters and the vouchers as two files, or a shorter period.");
  }
  return text;
}

export async function readTallyFile(file: File): Promise<string> {
  return textOfTallyFile(await file.arrayBuffer());
}
