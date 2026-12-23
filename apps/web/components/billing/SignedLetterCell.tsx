import type { FeeLetter } from "@/lib/api";

/** The signed engagement letter a fee came from (POST-B-332): its number, and the server's own sentence when the fee is not the signed one. */
export function SignedLetterCell({ letter }: { letter: FeeLetter | null | undefined }) {
  if (!letter) return <span className="text-ps-hint">Not linked</span>;
  return (
    <span>
      <span title={letter.title ?? undefined}>{letter.number ?? "Signed letter"}</span>
      {letter.difference && <span className="block mt-0.5 max-w-xs whitespace-normal text-xs text-state-attention">{letter.difference}</span>}
    </span>
  );
}
