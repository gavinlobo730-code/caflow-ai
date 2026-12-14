import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/lib/auth/AuthContext";
import { AuthGuard } from "@/lib/auth/AuthGuard";
import { SessionKeeper } from "@/components/auth/SessionKeeper";
import { AppShell } from "@/components/AppShell";
import { Toaster } from "@/components/ui/toaster";
import { ConfirmDialogHost } from "@/components/ui/confirm-dialog";
import { MonitoringInit } from "@/components/monitoring/MonitoringInit";
import { KeyboardRoom } from "@/components/KeyboardRoom";
import { AI_NAME } from "@/lib/brand";

const inter = Inter({ subsets: ["latin"] });

export const metadata: Metadata = {
  title: AI_NAME,
  description: "AI-powered operating system for modern accounting and advisory firms",
  manifest: "/manifest.json",
  // NO `themeColor` HERE. Next 14 moved it out of `metadata`, so this key was
  // silently DROPPED — the built page emits the <meta> below and nothing else,
  // which is how a second, contradictory chrome colour (#2563EB, a generic
  // blue that is this product's brand nowhere) sat in the file unnoticed. One
  // colour, declared in the two places that actually read it: the <meta> tag
  // below and public/manifest.json.
};

// `interactiveWidget: "resizes-content"`: on Android's browsers an open keyboard shrinks the page instead of covering it, so a
// box being typed in and a pop-up box both stay above it. iPhone browsers ignore this setting; components/KeyboardRoom does
// the same job there (the owner's phone check, 11-12-2026 IST). Width and scale are Next's own defaults, restated because
// declaring a viewport replaces them.
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  interactiveWidget: "resizes-content",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <head>
        <link rel="manifest" href="/manifest.json" />
        <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
        <link rel="icon" type="image/svg+xml" href="/logo.svg" />
        {/* `ps.ink` (#0D1635) exactly. A <meta> takes no class, so this and
            the manifest are the only two places a token has to be written
            out — and both were TWO off it, so the browser chrome and the app
            disagreed about the darkest ink by an amount nobody chose. */}
        <meta name="theme-color" content="#0D1635" />
        <script
          dangerouslySetInnerHTML={{
            __html: `if ('serviceWorker' in navigator) { window.addEventListener('load', function() { navigator.serviceWorker.register('/sw.js'); }); }`,
          }}
        />
      </head>
      <body className={inter.className}>
        {/* Outside the providers: a crash while signing in is one somebody has to hear about. */}
        <MonitoringInit />
        <KeyboardRoom />
        <AuthProvider>
          <SessionKeeper />
          <AuthGuard>
            <AppShell>{children}</AppShell>
          </AuthGuard>
        </AuthProvider>
        <Toaster />
        <ConfirmDialogHost />
      </body>
    </html>
  );
}
