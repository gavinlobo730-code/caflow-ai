"use client";

import { Button } from "@/components/ui/button";
import { useState, useEffect, useCallback, useRef } from "react";
// `Image` is aliased: lucide's icon of that name shadows next/image, which made
// jsx-a11y/alt-text flag this decorative SVG as a real image missing an alt.
import { Palette, Image as ImageIcon, Globe, Save, Upload, Eye } from "lucide-react";
import { useAuth } from "@/lib/auth/AuthContext";
import { ChangePart, ReadOnlyNotice } from "@/components/settings/ChangePart";
import { api, type ApiResp } from "@/lib/api/index";
import { UploadProgress } from "@/components/ui/upload-progress";
import type { UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import { PageHeader } from "@/components/ui/page-header";

// ── Types ──────────────────────────────────────────────────────────────────
interface Branding {
  id?: string;
  logo_url?: string | null;
  secondary_logo_url?: string | null;
  tagline?: string | null;
  primary_color: string;
  secondary_color: string;
  accent_color: string;
  font_family: string;
  social_links?: Record<string, string>;
}

const FONTS = ["Inter", "Roboto", "Poppins", "Lato", "Montserrat", "Open Sans", "Nunito"];

const DEFAULT_BRANDING: Branding = {
  logo_url: null,
  secondary_logo_url: null,
  tagline: "",
  primary_color: "#2563EB",
  secondary_color: "#1E40AF",
  accent_color: "#3B82F6",
  font_family: "Inter",
  social_links: {},
};

// ── Toast ──────────────────────────────────────────────────────────────────
function Toast({ message, type, onClose }: { message: string; type: "success" | "error"; onClose: () => void }) {
  useEffect(() => {
    const t = setTimeout(onClose, 4000);
    return () => clearTimeout(t);
  }, [onClose]);
  return (
    <div className={`fixed bottom-6 right-6 z-50 flex items-center gap-3 px-4 py-3 rounded-xl shadow-lg text-sm font-medium ${
      type === "success" ? "bg-state-ready text-white" : "bg-state-problem text-white"
    }`}>
      <span>{message}</span>
      <button onClick={onClose} className="opacity-70 hover:opacity-100 text-lg leading-none">×</button>
    </div>
  );
}

// ── Color Swatch Input ─────────────────────────────────────────────────────
function ColorInput({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <div>
      <label className="text-xs font-medium text-ps-label block mb-1">{label}</label>
      <div className="flex items-center gap-2">
        <div className="relative">
          <div className="w-8 h-8 rounded-lg border border-ps-border overflow-hidden cursor-pointer">
            <input
              type="color"
              aria-label={label}
              value={value}
              onChange={(e) => onChange(e.target.value.toUpperCase())}
              className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
            />
            <div className="w-full h-full" style={{ backgroundColor: value }} />
          </div>
        </div>
        <input
          type="text"
          value={value}
          onChange={(e) => {
            const v = e.target.value.toUpperCase();
            if (/^#[0-9A-F]{0,6}$/.test(v)) onChange(v);
          }}
          maxLength={7}
          aria-label={`${label} (hex code)`}
          placeholder="#000000"
          className="w-28 text-sm font-mono text-ps-ink border border-ps-border rounded-lg px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-brand bg-ps-bg"
        />
      </div>
    </div>
  );
}

// ── Live Preview ───────────────────────────────────────────────────────────
//
// WHAT THE INVOICE PDF READS OF THESE SETTINGS (`services/invoice_pdf_service.py`, on the practice's OWN fee invoice and on no other document): the logo above the title (a PNG, JPEG or
// WebP of up to 2,000,000 bytes that the server fetches within three seconds: an SVG, a larger file or one that does not answer is left off), the title "TAX INVOICE" in the PRIMARY colour, and the tagline under it unless the invoice template's header is Compact. Nothing
// reads the secondary colour, the accent colour, the font or the social links, so the preview draws none of them as if the invoice had them (POST-A-140 stopped it drawing the accent;
// POST-A-375 the secondary colour, the font, and the full-width band in the primary colour and the primary-coloured invoice number that the PDF does not have either). The top of the
// sketch is the top of the PDF: the logo, the title, the tagline, the firm. Each setting that is kept on file is shown as what it is, with the plain fact beside it. The invoice PDF is
// set in Helvetica whatever is chosen here.
function BrandingPreview({ branding, firmName }: { branding: Branding; firmName: string }) {
  return (
    <div className="rounded-xl border border-ps-border overflow-hidden shadow-sm bg-white px-5 py-4 space-y-3">
      {/* The top of the invoice PDF */}
      <div>
        {branding.logo_url && <img src={branding.logo_url} alt="Logo" className="h-8 object-contain mb-2" />}
        <p className="text-base font-bold" style={{ color: branding.primary_color }}>TAX INVOICE</p>
        {branding.tagline && <p className="text-xs text-ps-label">{branding.tagline}</p>}
        <p className="mt-2 text-sm font-medium text-ps-ink">{firmName || "Your Firm Name"}</p>
      </div>

      <div className="border-t border-ps-border pt-3 flex items-start justify-between">
        <div>
          <p className="text-xs text-ps-hint uppercase tracking-wide mb-0.5">Bill To</p>
          <p className="text-sm font-medium text-ps-ink">Sample Client Pvt. Ltd.</p>
          <p className="text-xs text-ps-label">123 Business Park, Mumbai</p>
        </div>
        <div className="text-right">
          <p className="text-xs text-ps-hint mb-0.5">Invoice No</p>
          <p className="text-sm font-bold text-ps-ink">INV-2025-001</p>
        </div>
      </div>

      <div className="border-t border-ps-border pt-3">
        <div className="flex justify-between text-xs text-ps-label mb-2">
          <span>Professional Services — FY 2025-26</span>
          <span className="font-medium text-ps-ink">Rs. 50,000.00</span>
        </div>
        <div className="flex justify-between text-xs text-ps-label">
          <span>GST @ 18%</span>
          <span className="font-medium text-ps-ink">Rs. 9,000.00</span>
        </div>
      </div>

      <div className="flex justify-between items-center border-t border-ps-border pt-3">
        <span className="text-sm font-semibold text-ps-ink">Total Due</span>
        <span className="text-base font-bold text-ps-ink">Rs. 59,000.00</span>
      </div>

      {/* The three settings no printed document reads. Each is a swatch (or a word) with the plain fact beside it; none is drawn as part of the invoice. */}
      <ul className="space-y-1 border-t border-ps-border pt-3 text-xs text-ps-label">
        <li className="flex items-center gap-2">
          <span aria-hidden="true" className="inline-block h-3 w-3 shrink-0 rounded-full border border-ps-border" style={{ backgroundColor: branding.secondary_color }} />
          Secondary colour: kept on file. The invoice PDF does not print it.
        </li>
        <li className="flex items-center gap-2">
          <span aria-hidden="true" className="inline-block h-3 w-3 shrink-0 rounded-full border border-ps-border" style={{ backgroundColor: branding.accent_color }} />
          Accent colour: kept on file. The invoice PDF does not print it.
        </li>
        <li>
          Font ({branding.font_family}): kept on file. The invoice PDF is always set in Helvetica.
        </li>
      </ul>
    </div>
  );
}

// ── Main Page ──────────────────────────────────────────────────────────────
export default function BrandingPage() {
  const { user } = useAuth();
  const [branding, setBranding] = useState<Branding>(DEFAULT_BRANDING);
  const firmName = "";
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [sent, setSent] = useState<BytesSent | null>(null);
  const [toast, setToast] = useState<{ message: string; type: "success" | "error" } | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const showToast = (message: string, type: "success" | "error") => setToast({ message, type });

  const load = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    try {
      const res = await api.branding.get() as ApiResp<{ branding: Branding }>;
      if (res.success && res.data.branding && Object.keys(res.data.branding).length > 0) {
        setBranding({ ...DEFAULT_BRANDING, ...res.data.branding });
      }
      setLoadError(null);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Failed to load branding settings";
      showToast(msg, "error");
      setLoadError(msg);
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => { load(); }, [load]);

  async function handleSave() {
    setSaving(true);
    try {
      await api.branding.update({
        logo_url: branding.logo_url || null,
        secondary_logo_url: branding.secondary_logo_url || null,
        tagline: branding.tagline || null,
        primary_color: branding.primary_color,
        secondary_color: branding.secondary_color,
        accent_color: branding.accent_color,
        font_family: branding.font_family,
        social_links: branding.social_links || {},
      });
      showToast("Branding saved successfully", "success");
    } catch (e) {
      showToast(e instanceof Error ? e.message : "Failed to save", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleLogoUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const res = await api.branding.uploadLogo(file, setSent) as ApiResp<{ logo_url: string }>;
      if (res.success) {
        setBranding((b) => ({ ...b, logo_url: res.data.logo_url }));
        showToast("Logo uploaded", "success");
      }
    } catch (e) {
      showToast(e instanceof Error ? e.message : "Upload failed", "error");
    } finally {
      setSent(null);
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  function update(field: keyof Branding, value: unknown) {
    setBranding((b) => ({ ...b, [field]: value }));
  }

  return (
    <>
      <div className="p-4 sm:p-6 max-w-5xl mx-auto space-y-5">
        {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}

        <PageHeader
          back={{ href: "/settings", label: "Settings" }}
          title="Firm Branding"
          subtitle="Set the logo, tagline and primary colour that your practice&apos;s own invoices print. The other settings here are kept on file; no document prints them."
        />

        <ReadOnlyNotice resource="branding" action="write" page="Firm Branding" />

        {loadError && !loading && (
          <div className="flex items-center justify-between gap-3 bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-3">
            <p className="text-xs text-state-problem">
              Couldn&apos;t load your saved branding — showing defaults. {loadError}
            </p>
            <button onClick={load} className="text-xs px-3 py-1.5 border border-state-problem-border rounded-lg hover:bg-state-problem-hover text-state-problem shrink-0">
              Retry
            </button>
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 max-sm:grid-cols-1">
          {/* ── Left: Settings ───────────────────────────────────────────── */}
          <ChangePart resource="branding" action="write" className="space-y-4">

            {/* Logo */}
            <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
              <div className="flex items-center gap-2.5 px-5 py-4 border-b border-ps-border">
                <ImageIcon size={15} className="text-ps-label" />
                <h2 className="text-sm font-semibold text-ps-ink">Logo</h2>
              </div>
              <div className="px-5 py-4 space-y-3">
                {branding.logo_url && (
                  <div className="flex items-center gap-3 p-3 bg-ps-bg rounded-lg border border-ps-border">
                    <img src={branding.logo_url} alt="Logo" className="h-10 object-contain" />
                    <button
                      onClick={() => update("logo_url", null)}
                      className="text-xs text-state-problem"
                    >
                      Remove
                    </button>
                  </div>
                )}
                <div className="flex gap-2">
                  <button
                    onClick={() => fileInputRef.current?.click()}
                    disabled={uploading}
                    className="flex items-center gap-1.5 px-3 py-1.5 border border-ps-border text-ps-label text-xs font-medium rounded-lg hover:bg-ps-bg disabled:opacity-50"
                  >
                    <Upload size={13} />
                    {uploading ? "Uploading…" : "Upload Logo"}
                  </button>
                  <input aria-label="Logo image to upload" ref={fileInputRef} type="file" accept="image/*" className="hidden" onChange={handleLogoUpload} />
                </div>
                <UploadProgress progress={sent} what="the logo" />
                <p className="text-xs text-ps-label">
                  The invoice PDF prints a PNG, JPEG or WebP logo of up to 2,000,000 bytes (about 2 MB) that the server can fetch within three seconds. An SVG, a larger file or one that does not answer in time is kept and shown here but is left off the invoice.
                </p>
                <div>
                  <label className="text-xs font-medium text-ps-label block mb-1">Or paste a URL</label>
                  <input aria-label="Or paste a URL"
                    type="url"
                    value={branding.logo_url ?? ""}
                    onChange={(e) => update("logo_url", e.target.value || null)}
                    placeholder="https://example.com/logo.png"
                    className="w-full text-sm text-ps-ink border border-ps-border rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-brand bg-ps-bg"
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-ps-label block mb-1">Tagline</label>
                  <input aria-label="Tagline"
                    type="text"
                    value={branding.tagline ?? ""}
                    onChange={(e) => update("tagline", e.target.value)}
                    placeholder="e.g. Chartered Accountants & Advisors"
                    className="w-full text-sm text-ps-ink border border-ps-border rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-brand bg-ps-bg"
                  />
                </div>
              </div>
            </div>

            {/* Colors */}
            <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
              <div className="flex items-center gap-2.5 px-5 py-4 border-b border-ps-border">
                <Palette size={15} className="text-ps-label" />
                <h2 className="text-sm font-semibold text-ps-ink">Brand Colors</h2>
              </div>
              <p className="px-5 pt-4 text-xs text-ps-label">
                Only the primary colour is printed (as the colour of the invoice title). The secondary and accent colours and the font are kept on file.
              </p>
              <div className="px-5 py-4 grid grid-cols-1 sm:grid-cols-3 gap-4">
                <ColorInput label="Primary Color" value={branding.primary_color} onChange={(v) => update("primary_color", v)} />
                <ColorInput label="Secondary Color" value={branding.secondary_color} onChange={(v) => update("secondary_color", v)} />
                <ColorInput label="Accent Color" value={branding.accent_color} onChange={(v) => update("accent_color", v)} />
              </div>
              <div className="px-5 pb-4">
                <label className="text-xs font-medium text-ps-label block mb-1">Font Family</label>
                <select aria-label="Font Family"
                  value={branding.font_family}
                  onChange={(e) => update("font_family", e.target.value)}
                  className="w-full text-sm text-ps-ink border border-ps-border rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-brand bg-ps-bg"
                >
                  {FONTS.map((f) => (
                    <option key={f} value={f} style={{ fontFamily: f }}>{f}</option>
                  ))}
                </select>
              </div>
            </div>

            {/* Social Links */}
            <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
              <div className="flex items-center gap-2.5 px-5 py-4 border-b border-ps-border">
                <Globe size={15} className="text-ps-label" />
                <h2 className="text-sm font-semibold text-ps-ink">Social Links</h2>
              </div>
              <p className="px-5 pt-4 text-xs text-ps-label">Kept on file. No document prints these links.</p>
              <div className="px-5 py-4 grid grid-cols-1 sm:grid-cols-2 gap-3">
                {(["linkedin", "twitter", "facebook", "instagram"] as const).map((platform) => (
                  <div key={platform}>
                    <label className="text-xs font-medium text-ps-label block mb-1 capitalize">{platform}</label>
                    <input aria-label={`${platform} address`}
                      type="url"
                      value={(branding.social_links ?? {})[platform] ?? ""}
                      onChange={(e) =>
                        update("social_links", { ...(branding.social_links ?? {}), [platform]: e.target.value || undefined })
                      }
                      placeholder={`https://${platform}.com/yourfirm`}
                      className="w-full text-sm text-ps-ink border border-ps-border rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-brand bg-ps-bg"
                    />
                  </div>
                ))}
              </div>
            </div>

            <div className="flex justify-end">
              <Button variant="plain" size="none" spinner={false}
                onClick={handleSave}
                disabled={saving || loading}
                className="flex items-center gap-2 px-5 py-2 bg-gold text-brand-dark text-sm font-medium rounded-lg hover:bg-gold-hover transition-colors disabled:opacity-50"
              >
                <Save size={14} />
                {saving ? "Saving…" : "Save Branding"}
              </Button>
            </div>
          </ChangePart>

          {/* ── Right: Live Preview ─────────────────────────────────────── */}
          <div className="space-y-3">
            <div className="flex items-center gap-2 text-sm font-medium text-ps-label">
              <Eye size={14} />
              Live Preview
            </div>
            <BrandingPreview branding={branding} firmName={firmName || "Your Firm"} />
            <p className="text-xs text-ps-hint text-center">
              A sketch of your practice&apos;s own invoice PDF. It prints the logo, the title in the primary colour and the tagline (not on a Compact header). It is not a copy of the page.
            </p>
          </div>
        </div>
      </div>
    </>
  );
}
