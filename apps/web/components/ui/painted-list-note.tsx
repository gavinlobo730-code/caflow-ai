import { readAtText } from "@/lib/cache/readCache";

/** What a list painted ahead of the real read says of itself: when it was read, and that it could not be refreshed if the real read failed (POST-A-124). */
export function PaintedListNote({ from, failed, className = "" }: { from: number | null; failed: boolean; className?: string }) {
  if (from === null) return null;
  return (
    <p role="status" className={`text-xs text-ps-hint ${className}`}>
      {failed
        ? `Showing the list as it was read at ${readAtText(from)}. It could not be refreshed, so it may not be current.`
        : `Showing the list as it was read at ${readAtText(from)} while the current one loads…`}
    </p>
  );
}
