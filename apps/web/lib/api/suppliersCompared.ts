/** The same supplier treated differently by two of the firm's clients (POST-B-183). */
import { request, type ApiResp } from "@/lib/api";

export interface TreatedAs { client_id: string; client_name: string; said: string; bills: number; taxable_paise: number; examples: { id: string; no: string | null; date: string }[] }
export interface TreatmentDifference { kind: string; title: string; about: string | null; clients: TreatedAs[] }
export interface ComparedSupplier { gstin: string; supplier: string; also_called: string[]; clients: number; taxable_paise: number; differences: TreatmentDifference[] }
export interface SuppliersCompared { financial_year: string; suppliers: ComparedSupplier[]; note: string; too_few_clients: boolean }

export const suppliersComparedApi = {
  read: (financialYear: string) => request<ApiResp<SuppliersCompared>>(`/api/supplier-treatment?financial_year=${encodeURIComponent(financialYear)}`),
};
