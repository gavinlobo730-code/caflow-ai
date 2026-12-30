import os
from typing import Optional
from repositories.base import BaseRepository
from core.exceptions import NotFoundError
from core.db_paging import fetch_all
from domain.practice import profitability
from core import db_provider

_USE_MOCK = not os.environ.get("SUPABASE_URL")

if _USE_MOCK:
    from mock_data import MOCK_INVOICES, INVOICE_INDEX


_get_db = db_provider.request_db


class InvoiceRepository(BaseRepository[dict]):

    def find_by_id(self, id: str, *, firm_id: str) -> Optional[dict]:
        if _USE_MOCK:
            inv = INVOICE_INDEX.get(id)
            return inv if inv and not inv.get("is_deleted") and inv.get("firm_id") == firm_id else None
        result = _get_db().table("fee_invoices").select("*").eq("id", id).eq("firm_id", firm_id).eq("is_deleted", False).maybe_single().execute()
        return result.data

    def find_all(
        self,
        firm_id: Optional[str] = None,
        client_id: Optional[str] = None,
        engagement_id: Optional[str] = None,
        status: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        **filters,
    ) -> list[dict]:
        if _USE_MOCK:
            invoices = list(MOCK_INVOICES)
            invoices = [i for i in invoices if not i.get("is_deleted")]
            if firm_id:
                invoices = [i for i in invoices if i.get("firm_id") == firm_id]
            if client_id:
                invoices = [i for i in invoices if i.get("client_id") == client_id]
            if engagement_id:
                invoices = [i for i in invoices if i.get("engagement_id") == engagement_id]
            if status:
                invoices = [i for i in invoices if i.get("status") == status]
            if date_from:
                invoices = [i for i in invoices if i.get("invoice_date", "") >= date_from]
            if date_to:
                invoices = [i for i in invoices if i.get("invoice_date", "") <= date_to]
            return invoices

        query = _get_db().table("fee_invoices").select("*").eq("is_deleted", False)
        if firm_id:
            query = query.eq("firm_id", firm_id)
        if client_id:
            query = query.eq("client_id", client_id)
        if engagement_id:
            query = query.eq("engagement_id", engagement_id)
        if status:
            query = query.eq("status", status)
        if date_from:
            query = query.gte("invoice_date", date_from)
        if date_to:
            query = query.lte("invoice_date", date_to)
        result = query.order("invoice_date", desc=True).execute()
        return result.data or []

    #: What a relationship-health score needs of a fee invoice: whose it is, how far along it is, when, and what it is for.
    HEALTH_COLUMNS = ("client_id", "status", "invoice_date", "total_paise")

    def find_for_health(self, firm_id: str) -> list[dict]:
        """The firm's live fee invoices, four columns, read with the privileged client and the firm's own scope.

        A client's relationship-health score is a property of THE CLIENT, not of whoever is looking, so it is computed
        from every invoice of that client whatever the caller's own row security would show of the fee tables. Read as
        the caller, a rule that keeps fee rows from every role below a Partner would have left a Manager's score with
        no invoices at all: the payment third pinned at 40, and no payment recommendation, with nothing on screen
        saying so. The caller is authorised by `rbac("ai", "read")` and confined to their own clients by
        `allowed_client_ids`, which the service applies; what leaves is the score and, for a caller who may read fees,
        the figures (`compute_relationship_health`'s `include_fee_figures`).
        """
        if _USE_MOCK:
            return [{k: i.get(k) for k in self.HEALTH_COLUMNS}
                    for i in self.find_all(firm_id=firm_id)]
        rows = (db_provider.service_db().table("fee_invoices").select(", ".join(self.HEALTH_COLUMNS))
                .eq("firm_id", firm_id).eq("is_deleted", False).execute().data)
        return rows or []

    def count_live_for_client(self, firm_id: str, client_id: str) -> int:
        """How many live (not deleted) fee invoices this client has: a COUNT, read with the privileged client.

        Same reason and same contract as `EngagementRepository.count_active_for_client`: the client-delete check must
        not read zero because the caller's own sign-in may not read fee rows, no figure leaves, the route has
        authorised the caller, and a failed read raises and is never a zero.
        """
        if _USE_MOCK:
            return len(self.find_all(firm_id=firm_id, client_id=client_id))
        res = (db_provider.service_db().table("fee_invoices").select("id", count="exact")
               .eq("firm_id", firm_id).eq("client_id", client_id).eq("is_deleted", False).execute())
        return res.count if res.count is not None else len(res.data or [])

    def find_by_id_or_raise(self, id: str, *, firm_id: str) -> dict:
        invoice = self.find_by_id(id, firm_id=firm_id)
        if not invoice:
            raise NotFoundError("Invoice", id)
        return invoice

    # THE EARLIER FEE INVOICES ARE READ-ONLY HISTORY (POST-B-193, the owner's decision of 20-11-2026). The writers that raised,
    # numbered, moved and deleted them (`create`, `update`, `change_status`, `delete`, `soft_delete`, the number generator) were
    # deleted on 3-12-2026 with the routes, services and nightly sweep that called them, so a write through this repository
    # raises `NotImplementedError` from `BaseRepository` rather than reaching the table. The practice bills on the sales engine.

    #: What a revenue figure needs of a fee invoice and no more: whose it is, what for, how far along, when, and the fee.
    REVENUE_COLUMNS = ("id", "client_id", "engagement_id", "status", "invoice_date", "amount_paise")

    def fee_revenue_rows(self, firm_id: str, date_from: str, date_to: str) -> list[dict]:
        """Every live fee invoice of the firm dated in the window that is revenue (issued, not a draft, not cancelled).

        ONE READ FOR EVERY REVENUE FIGURE (POST-B-321). The three `get_revenue_*` answers below and the screens behind
        them used to read `find_all`'s whole rows, unpaged, and add every status; they read these six columns instead,
        in keyset pages, so a firm with more than a thousand invoices in a window is not silently short, and what counts
        as revenue is `domain/practice/profitability` and nothing here.
        """
        if _USE_MOCK:
            return [
                {k: i.get(k) for k in self.REVENUE_COLUMNS}
                for i in MOCK_INVOICES
                if not i.get("is_deleted") and i.get("firm_id") == firm_id
                and date_from <= (i.get("invoice_date") or "") <= date_to
                and profitability.counts_as_revenue(i)
            ]
        return fetch_all(
            # A LITERAL, for `tests/test_paginated_selects_carry_their_key.py`, which reads the projection off the source to
            # check it holds the paging key; `tests/test_the_practices_profitability_is_true.py` holds it equal to REVENUE_COLUMNS.
            lambda: (_get_db().table("fee_invoices").select("id, client_id, engagement_id, status, invoice_date, amount_paise")
                     .eq("is_deleted", False).eq("firm_id", firm_id)
                     .gte("invoice_date", date_from).lte("invoice_date", date_to)
                     .in_("status", list(profitability.COUNTED_STATUSES))),
            key="id", label="fee invoices for revenue",
        )

    def get_revenue_by_client(self, firm_id: str, date_from: str, date_to: str) -> dict[str, int]:
        """Fee revenue (before GST, issued invoices only) per client: `{client_id: paise}`."""
        return profitability.revenue_by_client(self.fee_revenue_rows(firm_id, date_from, date_to))

invoice_repo = InvoiceRepository()
