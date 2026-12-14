import Link from "next/link";
import { Logo } from "./Logo";
import { appLinks, CONTACT } from "@/lib/site";
import { PRODUCT_NAME } from "../lib/brand.ts";

type FooterLink = { label: string; href: string; external?: boolean };

const COLUMNS: { title: string; links: FooterLink[] }[] = [
  {
    title: "Product",
    links: [
      { label: "Products", href: "/products" },
      { label: "Pricing", href: "/pricing" },
      { label: "Security", href: "/products#security" },
    ],
  },
  {
    title: "Company",
    links: [
      // The homepage from the top, not a page and not a fragment — see NAV in
      // lib/site.ts, which records why this has moved three times.
      { label: "Our Story", href: "/" },
      { label: "Support", href: "/support" },
      // Only when there is a mailbox to write to: the address it used to open did
      // not exist (PRE-A-026, lib/site.ts CONTACT).
      ...(CONTACT.email
        ? [{ label: "Contact", href: `mailto:${CONTACT.email}`, external: true }]
        : []),
    ],
  },
  {
    title: "Resources",
    links: [
      { label: "Guides", href: "/resources" },
      { label: "Compliance calendar", href: "/resources#calendar" },
      { label: "Help centre", href: "/support" },
    ],
  },
  {
    title: "Get started",
    links: [
      { label: "Book a demo", href: "/demo" },
      { label: "Sign in", href: "/access" },
      { label: "Client portal", href: appLinks.clientPortal, external: true },
    ],
  },
];

export function SiteFooter() {
  return (
    <footer className="relative overflow-hidden bg-brand-dark text-slate-400">
      <div className="bg-grid absolute inset-0 opacity-60" />
      <div className="relative mx-auto max-w-content px-[clamp(20px,6vw,72px)] py-14">
        <div className="grid gap-10 md:grid-cols-2 lg:grid-cols-[1.4fr_1fr_1fr_1fr_1fr]">
          <div className="max-w-xs">
            <Logo theme="dark" />
            <p className="mt-4 text-[13px] leading-relaxed text-slate-400">
              The AI-first platform for Indian CA firms — compliance,
              accounting, payroll and clients in one place.
            </p>
          </div>

          {COLUMNS.map((col) => (
            <div key={col.title}>
              <h4 className="text-[12px] font-semibold uppercase tracking-wider text-slate-500">
                {col.title}
              </h4>
              <ul className="mt-4 space-y-2.5">
                {col.links.map((link) => (
                  <li key={link.label}>
                    {link.external ? (
                      <a
                        href={link.href}
                        className="text-[14px] text-slate-400 transition-colors hover:text-white"
                      >
                        {link.label}
                      </a>
                    ) : (
                      <Link
                        href={link.href}
                        className="text-[14px] text-slate-400 transition-colors hover:text-white"
                      >
                        {link.label}
                      </Link>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>

        <div className="mt-12 flex flex-col items-start justify-between gap-4 border-t border-white/10 pt-6 sm:flex-row sm:items-center">
          <p className="text-[13px] text-slate-500">
            © 2026 {PRODUCT_NAME}. Built for Indian Chartered Accountants.
          </p>
          <div className="flex items-center gap-5 text-[13px] text-slate-500">
            {/* A legal-looking label goes to a page named for it, and there is no Terms link because there is no
                Terms page: both used to open /support, which read as a missing legal notice (PRE-B-015). The test
                beside the privacy page holds the rule; POST-B-259 adds the Terms link the day a document exists. */}
            <Link href="/privacy" className="hover:text-white">
              Privacy
            </Link>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-emerald-400" />
              Database in Mumbai
            </span>
          </div>
        </div>
      </div>
    </footer>
  );
}
