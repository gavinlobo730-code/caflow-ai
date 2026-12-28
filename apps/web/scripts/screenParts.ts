// A SCREEN THAT WAS SPLIT IS STILL ONE SCREEN TO A RULE THAT READS IT (POST-A-133).
//
// The payroll, fixed-asset and tax-computation screens each stood in one file of about 2,500 lines. Their tabs and sections now stand in files of their own,
// so a rule that reads "the payroll screen's code" and slices it from one function to the next would find half of it. `readScreen` hands such a rule the
// screen's own file followed by its parts, in the order they stood in before, and hands back any other file as it is.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");

export const SCREEN_PARTS: Record<string, readonly string[]> = {
  "components/payroll/PayrollWorkspace.tsx": [
    "components/payroll/payrollShared.tsx", "components/payroll/RunsTab.tsx", "components/payroll/StatutoryTab.tsx", "components/payroll/ReleaseTab.tsx",
    "components/payroll/OutputsTab.tsx", "components/payroll/StatutoryIdentityTab.tsx", "components/payroll/SalaryStructuresTab.tsx",
    "components/payroll/ReportsTab.tsx",
  ],
  "components/fixed-assets/FixedAssetsWorkspace.tsx": [
    "components/fixed-assets/fixedAssetsShared.tsx", "components/fixed-assets/DepreciationTab.tsx", "components/fixed-assets/DisposalTab.tsx",
    "components/fixed-assets/AssetMovementTab.tsx",
  ],
  "app/clients/[id]/tax/computation/page.tsx": [
    "components/tax/computationShared.ts", "components/tax/ClaimableCreditPanel.tsx", "components/tax/ComputationResult.tsx",
    "components/tax/DisallowancesSection.tsx",
  ],
};

/** A file's text, with its parts after it where the screen was split. Takes a path from anywhere, absolute or from `apps/web`. */
export function readScreen(file: string): string {
  const abs = path.isAbsolute(file) ? file : path.join(WEB, file);
  const rel = path.relative(WEB, abs).split(path.sep).join("/");
  return [rel, ...(SCREEN_PARTS[rel] ?? [])].map((f) => fs.readFileSync(path.join(WEB, f), "utf8")).join("\n");
}
