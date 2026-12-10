"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  LayoutDashboard,
  AlertOctagon,
  AlertTriangle,
  Bell,
  SlidersHorizontal,
} from "lucide-react";
import { cn, isExactPath } from "@/lib/utils";
import { useScreenAccess } from "@/lib/access/useScreenAccess";

const NAV_ITEMS = [
  { label: "Health Dashboard",   href: "/health",                  icon: LayoutDashboard },
  { label: "Critical Clients",   href: "/health/critical",         icon: AlertOctagon },
  { label: "At-Risk Clients",    href: "/health/at-risk",          icon: AlertTriangle },
  { label: "Health Alerts",      href: "/health/alerts",           icon: Bell },
  { label: "Override Controls",  href: "/health/overrides",        icon: SlidersHorizontal },
];

export function HealthPanel() {
  const pathname = usePathname();
  // Each entry is offered by the one table the menu and the page gate ask (POST-A-543).
  const { offered } = useScreenAccess();
  const items = NAV_ITEMS.filter((i) => offered(i.href));

  return (
    <div className="flex flex-col h-full text-white">
      {/* Header */}
      <div className="flex items-center gap-2 px-4 py-4 border-b border-white/10 shrink-0">
        <div className="w-6 h-6 rounded-md bg-white/10 flex items-center justify-center">
          <Activity size={12} className="text-white" />
        </div>
        <div>
          <p className="text-xs font-semibold text-white leading-none">Health</p>
          <p className="text-3xs text-white/70 mt-0.5 leading-none">Client health monitor</p>
        </div>
      </div>

      {/* Nav items */}
      <nav className="flex-1 overflow-y-auto py-2 px-2">
        {items.map(({ label, href, icon: Icon }) => {
          const isActive =
            href === "/health"
              ? isExactPath(pathname, "/health")
              : pathname === href || pathname.startsWith(href + "/");
          return (
            <Link
              key={href}
              href={href}
              className={cn(
                "flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium transition-colors mb-0.5",
                isActive
                  ? "bg-white text-brand after:ml-auto after:h-1.5 after:w-1.5 after:shrink-0 after:rounded-full after:bg-gold"
                  : "text-white/80 hover:text-white hover:bg-white/10"
              )}
            >
              <Icon size={13} className="shrink-0" />
              {label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
