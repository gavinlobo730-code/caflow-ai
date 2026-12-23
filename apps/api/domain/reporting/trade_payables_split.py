"""Trade payables on the face of the balance sheet, split as Schedule III prints them (POST-A-595).

Division I, Part I, 4(b): "Trade payables (A) total outstanding dues of micro enterprises and small enterprises; and (B) total
outstanding dues of creditors other than micro enterprises and small enterprises" (substituted by G.S.R. 679(E) of 4-9-2015).

THE CAPTION IS THE LEDGER'S AND (A) IS THE BILLS'
    The ledger holds what is owed to suppliers as one balance and does not know who each rupee is owed to. The bills do, and each
    supplier's MSMED class is a fact the CA records on the supplier. So (A) is what the bills of micro and small suppliers were still
    owed at the end of the day (`public.trade_payables_by_supplier_class`, migration 867), and (B) is the REST of the caption, so the two
    always add up to the figure above them.

WHAT IT WILL NOT DO
    * Put a supplier whose class nobody recorded in (B). That is the answer "not micro or small", which nobody gave, and IT Act
      s.43B(h) turns on the same class. While anything is owed to one, neither part is shown and the sentence says how much and to how
      many (the rule `domain/reporting/ageing` keeps for the note).
    * Hide a difference between the bills and the ledger. (B) takes it, because the caption is the ledger's, and the sentence says so and
      how much; where (A) alone is more than the whole caption there is no (B) to show, so neither part is.
    * Say which class a supplier was in on an earlier day. The class is recorded once and carries no date, so both years use today's.
"""
from __future__ import annotations

from typing import Mapping, Optional

from domain.money_sentence import rupee_text

CAPTION = "Trade payables"
LABEL_MSME = "(A) total outstanding dues of micro enterprises and small enterprises"
LABEL_OTHERS = "(B) total outstanding dues of creditors other than micro enterprises and small enterprises"

#: The database could not be asked. Said in place of the parts; the caption above them is the ledger's and stands.
UNREAD = "The split of trade payables could not be read just now. The total above it is the ledger's. Try again in a moment."
CLASS_IS_TODAYS = "Both years use each supplier's MSME class as it is recorded today."


def parts(caption_paise: int, owed: Optional[Mapping], day: str) -> tuple[Optional[int], Optional[int], list[str]]:
    """(A), (B) and what has to be said, for one day. `day` is written for a person. None for a part is not known, never nil."""
    if owed is None:
        return None, None, [UNREAD]
    msme, others = int(owed["msme_paise"]), int(owed["others_paise"])
    unclassified, suppliers = int(owed["unclassified_paise"]), int(owed["unclassified_suppliers"])
    if unclassified > 0:
        who = "1 supplier whose MSME class is" if suppliers == 1 else f"{suppliers} suppliers whose MSME class is"
        return None, None, [f"On {day}, {rupee_text(unclassified)} was owed to {who} not recorded, so the split is not known. Record it "
                            "on the Payables ageing report."]
    billed = msme + others
    if msme > caption_paise:
        return None, None, [f"On {day}, bills of micro and small suppliers come to {rupee_text(msme)} and the ledger's trade payables to "
                            f"{rupee_text(caption_paise)}, so the split is not shown. Compare the bills with the ledger first."]
    gap = caption_paise - billed
    said = [] if not gap else [
        f"On {day}, the open bills come to {rupee_text(billed)} and the ledger's trade payables to {rupee_text(caption_paise)}. "
        + (f"The {rupee_text(gap)} with no bill behind it is in (B): if any of it is owed to a micro or small enterprise, enter its bills."
           if gap > 0 else f"(B) is the ledger's figure, {rupee_text(-gap)} less than its bills.")]
    return msme, caption_paise - msme, said
