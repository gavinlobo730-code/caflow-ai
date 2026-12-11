"use client";
import { useEffect } from "react";
import { isTypingTarget, keyboardRoom, needsMoving, visibleTop } from "@/lib/layout/keyboardRoom";

/**
 * Keeps the box being typed in above a phone's keyboard (the owner's phone check, 11-12-2026 IST: the authenticator code was
 * hidden under it). Mounted once, in the root layout, so it works on the sign-in pages as well as inside the product.
 *
 * It writes two CSS variables on the page: --vv-top (where the visible part starts) and --kb-room (what the keyboard takes at
 * the bottom). The shared pop-up box and the bottom sheet sit between them, so a pop-up stays in the space above the keyboard.
 * And when a box is focused, or the keyboard changes size while one is, a box that is out of sight is scrolled to the middle
 * of what is left. On a laptop no keyboard opens, both variables stay 0px and nothing moves. Draws nothing.
 */
export function KeyboardRoom() {
  useEffect(() => {
    const vv = typeof window === "undefined" ? null : window.visualViewport;
    if (!vv) return;
    const root = document.documentElement;
    let frame = 0;
    let settle = 0;

    const typingTarget = (): HTMLElement | null => {
      const el = document.activeElement;
      if (!(el instanceof HTMLElement)) return null;
      const type = el instanceof HTMLInputElement ? el.type : null;
      return isTypingTarget(el.tagName, type, el.isContentEditable) ? el : null;
    };
    const reveal = () => {
      const el = typingTarget();
      if (!el) return;
      const box = el.getBoundingClientRect();
      if (needsMoving(box, { top: vv.offsetTop, height: vv.height })) el.scrollIntoView({ block: "center", inline: "nearest" });
    };
    const update = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const area = { top: vv.offsetTop, height: vv.height };
        const room = keyboardRoom(window.innerHeight, area);
        root.style.setProperty("--kb-room", `${room}px`);
        root.style.setProperty("--vv-top", `${room > 0 ? visibleTop(area) : 0}px`);
        if (room > 0) {
          root.dataset.keyboard = "open";
          reveal();
        } else {
          delete root.dataset.keyboard;
        }
      });
    };
    // A focused box is checked once the keyboard has had time to open (it slides up over about a quarter of a second).
    const onFocus = () => {
      window.clearTimeout(settle);
      settle = window.setTimeout(reveal, 320);
    };

    vv.addEventListener("resize", update);
    vv.addEventListener("scroll", update);
    document.addEventListener("focusin", onFocus);
    update();
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(settle);
      vv.removeEventListener("resize", update);
      vv.removeEventListener("scroll", update);
      document.removeEventListener("focusin", onFocus);
      root.style.removeProperty("--kb-room");
      root.style.removeProperty("--vv-top");
      delete root.dataset.keyboard;
    };
  }, []);
  return null;
}
