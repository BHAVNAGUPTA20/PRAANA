import "./globals.css";
import type { Metadata, Viewport } from "next";
import SW from "@/components/SW";

export const metadata: Metadata = {
  title: "PRAANA – Prepare · Recover · Reconnect",
  description: "Perioperative cancer-care companion and clinical continuity platform (working build – synthetic data only).",
  manifest: "/manifest.json",
};
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#0f5257" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}<SW /></body>
    </html>
  );
}
