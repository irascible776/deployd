import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "GhostShip — Deployment Control Plane",
  description: "Self-hosted Kubernetes deployment platform for trusted containerized HTTP apps",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased font-sans">
        <header className="border-b border-slate-800 bg-slate-950/80 px-6 py-4">
          <div className="mx-auto flex max-w-6xl items-center justify-between">
            <div className="flex items-center gap-6">
              <a href="/" className="flex items-center gap-2 text-lg font-semibold text-white">
                <span className="inline-block h-2.5 w-2.5 rounded-full bg-cyan-400" />
                GhostShip
              </a>
              <nav className="flex items-center gap-4 text-xs text-slate-300">
                <a href="/" className="hover:text-white">Projects</a>
                <a href="/jobs" className="hover:text-white">Jobs & Dead-Letter</a>
              </nav>
            </div>
            <span className="text-xs text-slate-400">
              Trusted K3s Control Plane · Read-only metrics labeled honestly
            </span>
          </div>
        </header>
        <main className="mx-auto max-w-6xl px-6 py-8">{children}</main>
      </body>
    </html>
  );
}

