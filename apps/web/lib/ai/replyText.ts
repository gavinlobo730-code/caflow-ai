/**
 * How an AI reply's text is read for drawing (POST-A-677). A model writes light markdown, and a reply used to show its bold
 * marks (`**`) as typed. This reads the few shapes a reply uses (a heading, a bullet, a numbered line, bold words) into
 * plain segments the screen draws as text: nothing is ever handed to the page as HTML, so a reply cannot place markup.
 * A `**` with no partner is left as typed rather than guessed at. A table a model writes in pipes (`| a | b |` with a
 * `|---|` line under the heading) is read as rows of cells, so it is drawn as a table and not as pipes and dashes.
 */

export interface Segment {
  text: string;
  bold: boolean;
}

export type Block =
  | { kind: "heading"; segments: Segment[] }
  | { kind: "bullet"; segments: Segment[] }
  | { kind: "numbered"; number: string; segments: Segment[] }
  | { kind: "para"; segments: Segment[] }
  | { kind: "table"; head: Segment[][]; rows: Segment[][][] }
  | { kind: "blank" };

const TABLE_LINE = /^\s*\|.*\|\s*$/;
const RULE_LINE = /^\s*\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{0,}:?\s*\|?\s*$/;

/** A pipe line's cells, its outer pipes dropped. */
function cells(line: string): string[] {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
}

/** One line's words with its bold runs: text between a pair of `**`. */
export function segments(line: string): Segment[] {
  const out: Segment[] = [];
  let rest = line;
  for (;;) {
    const open = rest.indexOf("**");
    const close = open < 0 ? -1 : rest.indexOf("**", open + 2);
    if (open < 0 || close < 0 || close === open + 2) {
      if (rest) out.push({ text: rest, bold: false });
      return out;
    }
    if (open > 0) out.push({ text: rest.slice(0, open), bold: false });
    out.push({ text: rest.slice(open + 2, close), bold: true });
    rest = rest.slice(close + 2);
  }
}

function readLine(raw: string): Block {
  const line = raw.replace(/\s+$/, "");
  if (!line.trim()) return { kind: "blank" };
  const heading = /^#{1,4}\s+(.*)$/.exec(line);
  if (heading) return { kind: "heading", segments: segments(heading[1].replace(/^\*\*(.*)\*\*$/, "$1")) };
  const bullet = /^\s*[-*•]\s+(.*)$/.exec(line);
  if (bullet) return { kind: "bullet", segments: segments(bullet[1]) };
  const numbered = /^\s*(\d{1,3})[.)]\s+(.*)$/.exec(line);
  if (numbered) return { kind: "numbered", number: numbered[1], segments: segments(numbered[2]) };
  return { kind: "para", segments: segments(line) };
}

export function readReply(text: string): Block[] {
  const lines = text.split("\n");
  const out: Block[] = [];
  for (let i = 0; i < lines.length; i++) {
    // A table: a pipe line, a rule line under it, then the pipe lines that follow.
    if (TABLE_LINE.test(lines[i]) && i + 1 < lines.length && RULE_LINE.test(lines[i + 1])) {
      const head = cells(lines[i]).map(segments);
      const rows: Segment[][][] = [];
      let j = i + 2;
      for (; j < lines.length && TABLE_LINE.test(lines[j]); j++) {
        if (!RULE_LINE.test(lines[j])) rows.push(cells(lines[j]).map(segments));
      }
      out.push({ kind: "table", head, rows });
      i = j - 1;
      continue;
    }
    out.push(readLine(lines[i]));
  }
  return out;
}
