import { request } from "@/lib/api";
import { readIncomeTaxBlocks, type IncomeTaxBlocks } from "@/lib/fixedAssets/incomeTaxBlocks";

/** The blocks an asset may be recorded in, or null where they could not be read: the caller says so. */
export async function fetchIncomeTaxBlocks(clientId: string): Promise<IncomeTaxBlocks | null> {
  try {
    return readIncomeTaxBlocks(await request<unknown>(`/api/fixed-assets/income-tax-blocks?client_id=${encodeURIComponent(clientId)}`));
  } catch {
    return null;
  }
}
