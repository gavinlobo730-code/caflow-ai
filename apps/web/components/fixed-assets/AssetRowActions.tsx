"use client";

import { usePermissions } from "@/lib/auth/AuthContext";
import { PapersButton } from "@/components/documents/RecordPapers";

/** What can be done to one asset from its row in the register: open the papers kept with it (POST-A-736), correct it (FA-10), or delete it. Reading the
 *  papers is anybody's who reads the register; the other two are the books' write tier, and the server decides what may actually be changed. */
export function AssetRowActions<T extends { id: string; asset_code?: string | null; asset_name: string }>({ asset, onCorrect, onDelete }: {
  asset: T; onCorrect: (asset: T) => void; onDelete: (asset: T) => void;
}) {
  const { can } = usePermissions();
  const mayWriteBooks = can("accounting", "write");
  return (
    <>
      <PapersButton kind="fixed-asset" recordId={asset.id} label={asset.asset_code ?? asset.asset_name} className="text-2xs text-link hover:underline" />
      {mayWriteBooks && (
        <>
          <button onClick={() => onCorrect(asset)} className="ml-3 text-2xs text-link hover:underline">Correct</button>
          <button onClick={() => onDelete(asset)} className="ml-3 text-2xs text-state-problem hover:underline">Delete</button>
        </>
      )}
    </>
  );
}
