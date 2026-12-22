/**
 * What a person says about a movement of goods, as the e-way bill route takes it. One builder for an invoice's bill and a delivery
 * challan's (POST-A-439), so the two cannot send Rule 138(10)'s inputs differently: the distance and the vehicle decide how long the
 * bill is valid, and a distance left blank is sent as nothing, never as zero.
 */
export interface EwayMovement {
  dispatch_from: string;
  ship_to: string;
  goods_description: string;
  hsn_code: string;
  distance_km: string;
  vehicle_type: string;
  transport_mode: string;
}

export function movementBody(f: EwayMovement, goodsIfBlank: string) {
  return {
    dispatch_from: f.dispatch_from.trim(),
    ship_to: f.ship_to.trim(),
    goods_description: f.goods_description.trim() || goodsIfBlank,
    hsn_code: f.hsn_code.trim() || undefined,
    distance_km: f.distance_km.trim() ? Number(f.distance_km.trim()) : undefined,
    vehicle_type: f.vehicle_type || undefined,
    transport_mode: f.transport_mode || undefined,
  };
}
