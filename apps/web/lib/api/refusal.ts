/** What a refusal's `detail` carries beside its sentence, or null (POST-A-033).
 *
 *  A door that refuses with `{ message, ... }` (the TDS statement held back as incomplete, with its `can_record_anyway` marker,
 *  POST-A-402) hands the rest back here, so a screen reads it as the refusal's `data`, as it read a 200 refusal's before the door
 *  answered an error status. `errorMessage` in lib/api says the `message`. A plain sentence, a validation list or a body that is
 *  not JSON carries nothing beside it. Read from a copy, so the response is left for `errorMessage`. */
export async function refusalData(res: Response): Promise<Record<string, unknown> | null> {
  try {
    const detail: unknown = (await res.clone().json())?.detail;
    if (!detail || typeof detail !== "object" || Array.isArray(detail)) return null;
    const rest = Object.fromEntries(Object.entries(detail).filter(([key]) => key !== "message"));
    return Object.keys(rest).length ? rest : null;
  } catch {
    return null;
  }
}
