"use client";
import { useEffect } from "react";
import { keepHeadingsInView } from "@/lib/table/headingsStay";

/** Keeps the headings of a long list in view while it is read, on every screen that draws a table. Mounted once, in the root layout. Draws nothing. */
export function HeadingsStay() {
  useEffect(() => keepHeadingsInView(document), []);
  return null;
}
