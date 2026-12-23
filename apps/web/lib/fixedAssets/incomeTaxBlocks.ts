/**
 * The names an asset's Income-tax block may be recorded under, as the SERVER lists them (POST-B-220).
 *
 * A block is a class of assets at one prescribed rate (Income-tax Act 1961 s.2(11)), and an asset and its block are matched by name, so a name
 * is chosen and not typed. The browser holds no list and no rate: `GET /api/fixed-assets/income-tax-blocks` serves the blocks there are, what
 * Appendix I puts in each, and the names this client already uses (`fetchIncomeTaxBlocks` asks it).
 */
import { arrayOrEmpty } from "../api/shape.ts";

export interface IncomeTaxBlock {
  key: string;
  rate_percent: number | null;
  includes: string[];
}

export interface IncomeTaxBlocks {
  blocks: IncomeTaxBlock[];
  inUse: string[];
}

export interface BlockOption {
  value: string;
  label: string;
}

/** What the server answered, or null where it could not be read or did not have the shape. */
export function readIncomeTaxBlocks(answer: unknown): IncomeTaxBlocks | null {
  const data = (answer as { success?: boolean; data?: { blocks?: unknown; in_use?: unknown } } | null);
  if (!data?.success || !Array.isArray(data.data?.blocks)) return null;
  return {
    blocks: data.data.blocks as IncomeTaxBlock[],
    inUse: arrayOrEmpty<unknown>(data.data.in_use).filter((n): n is string => typeof n === "string"),
  };
}

/** Every name there is to choose: the client's own first, then the blocks the client has no name for yet as the return names them. */
export function offeredNames(blocks: IncomeTaxBlocks | null): string[] {
  return blocks ? [...new Set([...blocks.inUse, ...blocks.blocks.map((b) => b.key)])] : [];
}

/** The choices of the picker. The name on file is always among them, so opening the form cannot lose it. */
export function blockOptions(blocks: IncomeTaxBlocks | null, onFile: string): BlockOption[] {
  const about = new Map((blocks?.blocks ?? []).map((b) => [b.key, arrayOrEmpty<string>(b.includes)]));
  const names = offeredNames(blocks);
  if (onFile && !names.includes(onFile)) names.unshift(onFile);
  return names.map((name) => {
    const holds = about.get(name) ?? [];
    return { value: name, label: holds.length ? `${name}: ${holds.join("; ")}` : name };
  });
}
