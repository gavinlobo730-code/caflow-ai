"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { CheckSquare, ListTodo, Clock, LayoutTemplate, Repeat, Workflow, ShieldCheck } from "lucide-react";
import { cn, isExactPath } from "@/lib/utils";
import { useScreenAccess } from "@/lib/access/useScreenAccess";

const WORK_ITEMS = [
  { href: "/work", label: "All Work", icon: CheckSquare },
  { href: "/tasks", label: "Tasks", icon: ListTodo },
  { href: "/tasks/recurring", label: "Recurring Tasks", icon: Repeat },
  { href: "/tasks/templates", label: "Task Templates", icon: LayoutTemplate },
  { href: "/time", label: "Time Tracking", icon: Clock },
];

// Workflow-automation engine (templates/instances/its own approval steps) —
// distinct from Team's /approvals (general staff-request approvals).
const AUTOMATION_ITEMS = [
  { href: "/workflows", label: "Workflow Automation", icon: Workflow },
  { href: "/workflows/approvals", label: "Workflow Approvals", icon: ShieldCheck },
];

export function WorkPanel() {
  const pathname = usePathname();
  // Each entry is offered by the one table the menu and the page gate ask (POST-A-543).
  const { offered } = useScreenAccess();
  const work = WORK_ITEMS.filter((i) => offered(i.href));
  const automation = AUTOMATION_ITEMS.filter((i) => offered(i.href));

  return (
    <div className="flex flex-col h-full">
      <div className="px-4 py-3 border-b border-white/10 shrink-0">
        <p className="text-sm font-semibold text-white">Work</p>
        <p className="text-2xs text-white/70 mt-0.5">Personal execution</p>
      </div>

      <nav className="flex-1 overflow-y-auto py-2 px-2">
        <p className="text-3xs font-semibold uppercase tracking-[0.08em] text-white/60 px-2 mb-1.5 mt-1">
          My Work
        </p>
        <div className="space-y-0.5">
          {work.map(({ href, label, icon: Icon }) => {
            const active = isExactPath(pathname, href);
            return (
              <Link
                key={href}
                href={href}
                className={cn(
                  "flex items-center gap-2.5 px-2.5 py-2 rounded-[7px] text-xs font-medium transition-all duration-75",
                  active
                    ? "bg-white text-brand after:ml-auto after:h-1.5 after:w-1.5 after:shrink-0 after:rounded-full after:bg-gold"
                    : "text-white/80 hover:bg-white/10 hover:text-white"
                )}
              >
                <Icon
                  size={15}
                  className={cn(
                    "shrink-0",
                    active ? "text-brand" : "text-white/60"
                  )}
                />
                <span className="truncate">{label}</span>
              </Link>
            );
          })}
        </div>

        <p className="text-3xs font-semibold uppercase tracking-[0.08em] text-white/60 px-2 mb-1.5 mt-4">
          Automation
        </p>
        <div className="space-y-0.5">
          {automation.map(({ href, label, icon: Icon }) => {
            const active = isExactPath(pathname, href);
            return (
              <Link
                key={href}
                href={href}
                className={cn(
                  "flex items-center gap-2.5 px-2.5 py-2 rounded-[7px] text-xs font-medium transition-all duration-75",
                  active
                    ? "bg-white text-brand after:ml-auto after:h-1.5 after:w-1.5 after:shrink-0 after:rounded-full after:bg-gold"
                    : "text-white/80 hover:bg-white/10 hover:text-white"
                )}
              >
                <Icon
                  size={15}
                  className={cn(
                    "shrink-0",
                    active ? "text-brand" : "text-white/60"
                  )}
                />
                <span className="truncate">{label}</span>
              </Link>
            );
          })}
        </div>
      </nav>
    </div>
  );
}
