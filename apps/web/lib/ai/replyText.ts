/**
 * How an AI reply's text is read for drawing (POST-A-677). A model writes light markdown, and a reply used to show its bold
 * marks (`**`) as typed. This reads the few shapes a reply uses (a heading, a bullet, a numbered line, bold words) into
 * plain segments the screen draws as text: nothing is ever handed to the page as HTML, so a reply cannot place markup.
 * A `**` with no partner is left as typed rather than guessed at.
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
  | { kind: "blank" };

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

export function readReply(text: string): Block[] {
  return text.split("\n").map((raw): Block => {
    const line = raw.replace(/\s+$/, "");
    if (!line.trim()) return { kind: "blank" };
    const heading = /^#{1,4}\s+(.*)$/.exec(line);
    if (heading) return { kind: "heading", segments: segments(heading[1].replace(/^\*\*(.*)\*\*$/, "$1")) };
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line);
    if (bullet) return { kind: "bullet", segments: segments(bullet[1]) };
    const numbered = /^\s*(\d{1,3})[.)]\s+(.*)$/.exec(line);
    if (numbered) return { kind: "numbered", number: numbered[1], segments: segments(numbered[2]) };
    return { kind: "para", segments: segments(line) };
  });
}
