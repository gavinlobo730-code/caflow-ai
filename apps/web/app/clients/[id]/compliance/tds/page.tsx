"use client";
// A client's TDS screen. It lives in components/tds/TdsWorkspace so that Reports can draw it to read, from the same code,
// without its buttons (the owner's rule of 11-12-2026, IST: a report opens inside Reports to be read, and is filed or
// worked in its own section).
import TdsWorkspace from "@/components/tds/TdsWorkspace";

export default function TdsPage() {
  return <TdsWorkspace />;
}
