/**
 * How two people or companies are connected, in words (POST-A-162). A link is stored once with a direction, "from is this of to", and is read from either end, so
 * the same row says "Holding company of Beta" on one page and "Subsidiary of Alpha" on the other. The kinds are the server's own two lists.
 */
export type Link = {
  id: string; relationship_type: string; from_entity_id: string; to_entity_id: string; related_entity_id: string; related_entity_name: string | null;
  ownership_percent?: number | null; effective_from?: string | null; effective_to?: string | null; notes?: string | null; description?: string | null;
};
export type LinkTable = "ownership" | "people";

/** Each kind: what `from` is called, and what `to` is called looking back. The company kinds are Companies Act 2013 s.2(6), (46) and (87). */
export const LINK_KINDS: Record<string, { table: LinkTable; from: string; to: string }> = {
  holding: { table: "ownership", from: "Holding company of", to: "Subsidiary of" },
  subsidiary: { table: "ownership", from: "Subsidiary of", to: "Holding company of" },
  associate: { table: "ownership", from: "Associate company of", to: "Has as its associate company" },
  joint_venture: { table: "ownership", from: "Joint venture of", to: "Has as its joint venture" },
  related_party: { table: "ownership", from: "Related party of", to: "Related party of" },
  Spouse: { table: "people", from: "Spouse of", to: "Spouse of" },
  Parent: { table: "people", from: "Parent of", to: "Child of" },
  Child: { table: "people", from: "Child of", to: "Parent of" },
  "Brother or sister": { table: "people", from: "Brother or sister of", to: "Brother or sister of" },
  "Other relative": { table: "people", from: "Relative of", to: "Relative of" },
  "Business partner": { table: "people", from: "Business partner of", to: "Business partner of" },
  Other: { table: "people", from: "Connected to", to: "Connected to" },
};

/** What this person or company is of the one at the other end. A kind this file does not know is said as it is stored. */
export function linkWords(link: Pick<Link, "relationship_type" | "from_entity_id">, entityId: string): string {
  const kind = LINK_KINDS[link.relationship_type];
  if (!kind) return link.relationship_type.replace(/_/g, " ");
  return link.from_entity_id === entityId ? kind.from : kind.to;
}
