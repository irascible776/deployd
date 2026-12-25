import type { Metadata } from "next";
import "./globals.css";
import { AppShellHeader } from "@/components/app_shell_header";

export const metadata: Metadata = {
  title: "deployd",
  description: "Self-hosted deployment dashboard for containerized HTTP apps",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <AppShellHeader />
        <main className="mx-auto max-w-5xl px-4 pb-12 pt-7 sm:px-6">
          {children}
        </main>
      </body>
    </html>
  );
}
