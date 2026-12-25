/**
 * The key that ships in the browser's bundle must be the PUBLIC one (POST-A-893).
 *
 * `NEXT_PUBLIC_SUPABASE_ANON_KEY` is written into the JavaScript every visitor downloads. The public key is meant for that: row security binds
 * it. The server's key bypasses row security, so shipping it would hand every firm's books to anybody who opened the page. When the
 * keys are changed for Supabase's newer kind, two boxes that look alike are filled by hand, so a build given the server's key stops.
 * Returns the sentence to stop with, or "" for the public key of either kind (`anon`, or a publishable key) and for a stand-in.
 */
export function serverKeyProblem(key) {
  const value = String(key || "").trim();
  if (value.startsWith("sb_secret_")) return "NEXT_PUBLIC_SUPABASE_ANON_KEY is a SECRET key. It would be published to every browser: use the publishable key.";
  const claims = Buffer.from(value.split(".")[1] || "", "base64url").toString("utf8");
  return /"role"\s*:\s*"service_role"/.test(claims)
    ? "NEXT_PUBLIC_SUPABASE_ANON_KEY is the SERVICE key. It would be published to every browser: use the anon or the publishable key."
    : "";
}
