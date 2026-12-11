"use client";
// A client's Form 26AS reconciliation. It lives in components/tax/Form26ASRecon so that Reports can draw it to read, from
// the same code, without its buttons (the owner's rule of 11-12-2026, IST).
import Form26ASRecon from "@/components/tax/Form26ASRecon";

export default function Form26ASPage() {
  return <Form26ASRecon />;
}
