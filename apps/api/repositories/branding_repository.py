from typing import Optional
from repositories.base import BaseRepository
from core import db_provider


# ── Mock stores ───────────────────────────────────────────────────────────────


_get_db = db_provider.request_db


#: Every write, and the four reads a document or a mail is drawn from. Those four are named by the firm and are asked for by whoever makes the document, who may well not be somebody who may
#: open Settings: read on their own sign-in the row security of these tables answered with nothing, and the page went out with no logo, no bank account and the default words (POST-B-207).
_svc = db_provider.service_db


class BrandingRepository(BaseRepository[dict]):

    # ── firm_branding ─────────────────────────────────────────────────────────

    def get_branding(self, firm_id: str) -> Optional[dict]:
        r = _svc().table("firm_branding").select("*").eq("firm_id", firm_id).maybe_single().execute()
        return r.data

    def upsert_branding(self, firm_id: str, data: dict) -> dict:
        payload = {**data, "firm_id": firm_id, "updated_at": self.now_iso()}
        r = _svc().table("firm_branding").upsert(payload, on_conflict="firm_id").execute()
        return r.data[0]

    # ── invoice_settings ──────────────────────────────────────────────────────

    def get_invoice_settings(self, firm_id: str) -> Optional[dict]:
        r = _svc().table("invoice_settings").select("*").eq("firm_id", firm_id).maybe_single().execute()
        return r.data

    def upsert_invoice_settings(self, firm_id: str, data: dict) -> dict:
        payload = {**data, "firm_id": firm_id, "updated_at": self.now_iso()}
        r = _svc().table("invoice_settings").upsert(payload, on_conflict="firm_id").execute()
        return r.data[0]

    # ── invoice_templates ─────────────────────────────────────────────────────

    def list_invoice_templates(self, firm_id: str) -> list[dict]:
        r = _get_db().table("invoice_templates").select("*").eq("firm_id", firm_id).order("created_at").execute()
        return r.data or []

    def get_default_invoice_template(self, firm_id: str) -> Optional[dict]:
        """The layout this firm's own invoices are rendered with (SALES-13).

        THE READER THIS TABLE NEVER HAD. `invoice_templates` has been written
        by a full Settings screen since migration 126 and nothing read a single
        column of it — see `domain/branding/invoice_layout.py`.

        BOTH `is_default` AND `is_active`. The partial unique index is on
        `(firm_id) WHERE is_default`, so a firm cannot have two defaults; it
        says nothing about a default somebody has since deactivated, and
        rendering a deactivated layout would honour a decision the CA has
        withdrawn. None means the firm has never chosen one, which is every
        firm that has not opened the screen, and the renderer then uses
        migration 126's own defaults.
        """
        r = (_svc().table("invoice_templates")
             .select("id, firm_id, name, template_type, logo_position, "
                     "header_style, footer_style, signature_placement, "
                     "is_active, is_default")
             .eq("firm_id", firm_id).eq("is_default", True)
             .eq("is_active", True).limit(1).execute())
        rows = r.data or []
        return rows[0] if rows else None

    def get_invoice_template(self, template_id: str, *, firm_id: str) -> Optional[dict]:
        r = _get_db().table("invoice_templates").select("*").eq("id", template_id).eq("firm_id", firm_id).maybe_single().execute()
        return r.data

    def create_invoice_template(self, data: dict) -> dict:
        payload = {**data, "created_at": self.now_iso(), "updated_at": self.now_iso()}
        r = _svc().table("invoice_templates").insert(payload).execute()
        return r.data[0]

    def update_invoice_template(self, template_id: str, data: dict, *, firm_id: str) -> Optional[dict]:
        r = _svc().table("invoice_templates").update({**data, "updated_at": self.now_iso()}).eq("id", template_id).eq("firm_id", firm_id).execute()
        return r.data[0] if r.data else None

    def set_default_template(self, firm_id: str, template_id: str) -> bool:
        # Clear current default, then set new one (two ops; partial failure safe since UNIQUE index prevents two defaults)
        _svc().table("invoice_templates").update({"is_default": False}).eq("firm_id", firm_id).eq("is_default", True).execute()
        r = _svc().table("invoice_templates").update({"is_default": True, "updated_at": self.now_iso()}).eq("id", template_id).eq("firm_id", firm_id).execute()
        return bool(r.data)

    def clear_default_templates(self, firm_id: str) -> None:
        """Clear is_default on all templates for the firm (pre-insert step when creating a new default)."""
        _svc().table("invoice_templates").update({"is_default": False}).eq("firm_id", firm_id).eq("is_default", True).execute()

    def delete_invoice_template(self, template_id: str, *, firm_id: str) -> bool:
        _svc().table("invoice_templates").delete().eq("id", template_id).eq("firm_id", firm_id).execute()
        return True

    # ── email_templates ───────────────────────────────────────────────────────

    def list_email_templates(self, firm_id: str) -> list[dict]:
        r = _get_db().table("email_templates").select("*").eq("firm_id", firm_id).order("template_type").execute()
        return r.data or []

    def get_email_template(self, template_id: str, *, firm_id: str) -> Optional[dict]:
        r = _get_db().table("email_templates").select("*").eq("id", template_id).eq("firm_id", firm_id).maybe_single().execute()
        return r.data

    def get_active_email_template(self, firm_id: str,
                                  template_type: str) -> Optional[dict]:
        """The wording this firm sends this kind of mail in (SALES-13).

        THE READER THIS TABLE NEVER HAD either: `services/email_service.py`
        mentioned no template at all and every body was a hard-coded
        f-string, so a CA who rewrote the invoice email watched the product
        send the stock one.

        `is_active` is the key the partial unique index is built on — one
        active template per kind per firm — so an inactive row is a previous
        wording kept for the record and is not sent.
        """
        r = (_svc().table("email_templates")
             .select("id, firm_id, template_type, subject, body, is_active")
             .eq("firm_id", firm_id).eq("template_type", template_type)
             .eq("is_active", True).limit(1).execute())
        rows = r.data or []
        return rows[0] if rows else None

    def upsert_email_template(self, firm_id: str, template_type: str, data: dict) -> dict:
        """Create or replace the active template for the given type."""
        # Partial unique index (WHERE is_active=true) cannot be used with ON CONFLICT.
        # Look up existing active record first, then update or insert.
        existing_r = (
            _svc()
            .table("email_templates")
            .select("id")
            .eq("firm_id", firm_id)
            .eq("template_type", template_type)
            .eq("is_active", True)
            .maybe_single()
            .execute()
        )
        if existing_r.data:
            r = (
                _svc()
                .table("email_templates")
                .update({**data, "updated_at": self.now_iso()})
                .eq("id", existing_r.data["id"])
                .execute()
            )
            return r.data[0]
        r = (
            _svc()
            .table("email_templates")
            .insert({
                "firm_id": firm_id,
                "template_type": template_type,
                **data,
                "created_at": self.now_iso(),
                "updated_at": self.now_iso(),
            })
            .execute()
        )
        return r.data[0]

    def delete_email_template(self, template_id: str, *, firm_id: str) -> bool:
        _svc().table("email_templates").delete().eq("id", template_id).eq("firm_id", firm_id).execute()
        return True


branding_repo = BrandingRepository()
