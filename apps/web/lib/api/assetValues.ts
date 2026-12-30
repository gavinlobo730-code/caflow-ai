/** Fixed assets revalued or impaired (POST-B-222). Every figure and sentence is the server's (`services/fixed_asset_valuation_service.py`). */
import { request, type ApiResp } from "./index";
import type { ValueChangeKind } from "@/lib/fixedAssets/valueChange";
import type { Body } from "@/lib/api/contract";

export interface ValueMoves {
  stood_at_paise: number; stands_at_paise: number; gross_paise: number; accumulated_paise: number; impairment_paise: number; surplus_paise: number; loss_paise: number;
  gain_paise: number; earnings_paise: number;
}
export interface ValuedAsset extends ValueMoves { asset_id: string; asset_code: string | null; asset_name: string | null; asset_category: string | null; given_paise: number | null }
export interface PreviewedAsset extends ValuedAsset {
  notes: string[]; first_month: string | null; useful_life_years: number | null; month_charge_before_paise: number | null; month_charge_paise: number | null;
}
export interface LedgerLeg { account_id: string; account_name: string; debit_paise: number; credit_paise: number }
export interface ValueChangePreview {
  kind: ValueChangeKind; title: string; valued_on: string; charges_from: string | null; asset_category: string | null; assets: PreviewedAsset[]; notes: string[];
  totals: ValueMoves & { assets: number }; entry: LedgerLeg[];
}
export interface ValueChange {
  id: string; valuation_no: string; kind: ValueChangeKind; title: string; valued_on: string; charges_from: string | null; asset_category: string | null;
  journal_entry_id: string | null; taken_back: boolean; totals: Partial<ValueMoves & { assets: number }>;
}
export interface ValueChangeInFull extends ValueChange { assets: (ValuedAsset & { basis: string | null })[]; said: string[] }

export const assetValuesApi = {
  list: (clientId: string) => request<ApiResp<{ entries: ValueChange[] }>>(`/api/fixed-assets/valuations?client_id=${encodeURIComponent(clientId)}`),
  one: (id: string) => request<ApiResp<ValueChangeInFull>>(`/api/fixed-assets/valuations/${encodeURIComponent(id)}`),
  preview: (body: Body<"POST /api/fixed-assets/valuations/preview">) =>
    request<ApiResp<ValueChangePreview>>("/api/fixed-assets/valuations/preview", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/fixed-assets/valuations/preview">) }),
  record: (body: Body<"POST /api/fixed-assets/valuations">) =>
    request<ApiResp<{ id: string; valuation_no: string }>>("/api/fixed-assets/valuations", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/fixed-assets/valuations">) }),
  takeBack: (id: string) =>
    request<ApiResp<{ id: string; valuation_no: string }>>(`/api/fixed-assets/valuations/${encodeURIComponent(id)}/take-back`, { method: "POST" }),
};
