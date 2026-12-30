import type { Body } from "../api/contract.ts";

/**
 * What a person says about a movement of goods, as the e-way bill route takes it. One builder for an invoice's bill and a delivery
 * challan's (POST-A-439), so the two cannot send Rule 138(10)'s inputs differently: the distance and the vehicle decide how long the
 * bill is valid, and a distance left blank is sent as nothing, never as zero.
 *
 * The second half is what the e-way bill portal's bulk upload asks for beside the rest (POST-B-116, migration 919). All of it is optional
 * here: what a bill still needs before it can go in that file is the server's answer.
 */
export interface EwayMovement {
  dispatch_from: string;
  ship_to: string;
  goods_description: string;
  hsn_code: string;
  distance_km: string;
  vehicle_type: string;
  transport_mode: string;
  vehicle_number: string;
  transporter_id: string;
  transporter_name: string;
  transport_doc_no: string;
  /** An ISO date, or "" where none is given. */
  transport_doc_date: string;
  /** Why goods on a challan move: the portal's own code, as text. Blank for an invoice, whose reason is the invoice's. */
  sub_supply_type: string;
  sub_supply_desc: string;
  dispatch_address: string;
  dispatch_place: string;
  dispatch_pincode: string;
  ship_to_address: string;
  ship_to_place: string;
  ship_to_pincode: string;
}

/** Why goods on a delivery challan move, in the portal's list for a movement out. Held to the server's own list by
 *  apps/api/tests/test_the_e_way_portals_files_are_its_own_shape_and_say_what_they_left_out.py. */
export const CHALLAN_SUB_TYPES: [string, string][] = [
  ["4", "Job work"], ["5", "For own use"], ["8", "Others"], ["9", "SKD, CKD or lots"], ["10", "Line sales"],
  ["11", "Recipient not known"], ["12", "Exhibition or fairs"],
];
export const OTHERS = "8";

const BLANK: EwayMovement = {
  dispatch_from: "", ship_to: "", goods_description: "", hsn_code: "", distance_km: "", vehicle_type: "regular", transport_mode: "road",
  vehicle_number: "", transporter_id: "", transporter_name: "", transport_doc_no: "", transport_doc_date: "", sub_supply_type: "", sub_supply_desc: "",
  dispatch_address: "", dispatch_place: "", dispatch_pincode: "", ship_to_address: "", ship_to_place: "", ship_to_pincode: "",
};

/** A form's first values: what the document gives, or what a draft already says. */
export function movementFrom(known: Partial<Record<keyof EwayMovement, string | number | null | undefined>>): EwayMovement {
  const out = { ...BLANK };
  for (const key of Object.keys(BLANK) as (keyof EwayMovement)[]) {
    const v = known[key];
    if (v !== null && v !== undefined && v !== "") out[key] = key === "transport_doc_date" ? String(v).slice(0, 10) : String(v);
  }
  return out;
}

/** An invoice's own two States. The goods go to the place of supply, which until POST-B-116 was put in the box they LEAVE from; they leave from the State
 *  of the registration the invoice is under, which within a State is the same one. Neither known: a blank to fill, never a guess. */
export function ewayStart(inv: { supply_state_code?: string | null; is_interstate?: boolean | null; registration_gstin?: string | null;
                                 lines: { hsn_sac?: string | null }[] }): EwayMovement {
  const to = (inv.supply_state_code ?? "").trim();
  const from = (inv.registration_gstin ?? "").slice(0, 2) || (inv.is_interstate === false ? to : "");
  return movementFrom({ dispatch_from: from, ship_to: to === "96" ? "" : to, hsn_code: inv.lines[0]?.hsn_sac });
}

const text = (v: string) => v.trim() || undefined;
const number = (v: string) => (v.trim() ? Number(v.trim()) : undefined);

type Asked = Body<"POST /api/eway-bill/records">;

export function movementBody(f: EwayMovement, goodsIfBlank: string) {
  return {
    dispatch_from: f.dispatch_from.trim(),
    ship_to: f.ship_to.trim(),
    goods_description: f.goods_description.trim() || goodsIfBlank,
    hsn_code: text(f.hsn_code),
    distance_km: number(f.distance_km),
    vehicle_type: (f.vehicle_type || undefined) as Asked["vehicle_type"],
    transport_mode: (f.transport_mode || undefined) as Asked["transport_mode"],
    vehicle_number: text(f.vehicle_number),
    transporter_id: text(f.transporter_id),
    transporter_name: text(f.transporter_name),
    transport_doc_no: text(f.transport_doc_no),
    transport_doc_date: f.transport_doc_date || undefined,
    sub_supply_type: number(f.sub_supply_type) as Asked["sub_supply_type"],
    sub_supply_desc: f.sub_supply_type === OTHERS ? text(f.sub_supply_desc) : undefined,
    dispatch_address: text(f.dispatch_address),
    dispatch_place: text(f.dispatch_place),
    dispatch_pincode: text(f.dispatch_pincode),
    ship_to_address: text(f.ship_to_address),
    ship_to_place: text(f.ship_to_place),
    ship_to_pincode: text(f.ship_to_pincode),
  };
}

/** A draft completed: every box the form showed is sent, and one that was cleared is sent as null, so it is cleared on the record too. */
export function completionBody(f: EwayMovement, goodsIfBlank: string): Record<string, string | number | null> {
  return Object.fromEntries(Object.entries(movementBody(f, goodsIfBlank)).map(([k, v]) => [k, v ?? null]));
}
