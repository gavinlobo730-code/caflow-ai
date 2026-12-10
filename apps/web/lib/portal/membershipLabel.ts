/**
 * How the client portal names one of the companies a login may open (POST-A-702): the company, then the firm that keeps its
 * books, for example "Sharma Textiles Pvt Ltd (Mehta & Co)". The server reads both names (`GET /api/portal/memberships`); this
 * only puts them together. A name the server could not read is never replaced by the client's id: the label says "A company".
 */
export interface PortalMembership {
  client_id: string;
  company: string | null;
  firm: string | null;
}

export function membershipLabel(m: Pick<PortalMembership, "company" | "firm">): string {
  const company = m.company?.trim() || "A company";
  const firm = m.firm?.trim();
  return firm ? `${company} (${firm})` : company;
}
