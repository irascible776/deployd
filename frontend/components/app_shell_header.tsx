"use client";

import { usePathname } from "next/navigation";
import { GRAFANA_URL } from "@/lib/ghostship_api";

export function AppShellHeader() {
  const pathname = usePathname();
  const isJobs = pathname.startsWith("/jobs");

  return (
    <header className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 pt-7 sm:px-6 sm:pt-9">
      <div className="flex flex-wrap items-center gap-4 sm:gap-5">
        <a
          href="/"
          className="text-xl font-semibold tracking-tight text-[#e6f2f4] hover:opacity-90"
        >
          deployd
        </a>
        <nav className="tile-glass inline-flex flex-wrap items-center gap-1 rounded-full p-1">
          <a
            href="/"
            className={`bento-tab ${!isJobs ? "bento-tab-active" : ""}`}
          >
            Dashboard
          </a>
          <a href="/#projects" className="bento-tab">Projects</a>
          <a href="/#deployments" className="bento-tab">Deployments</a>
          <a
            href={GRAFANA_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="bento-tab"
          >
            Monitoring ↗
          </a>
          <a
            href="/jobs"
            className={`bento-tab ${isJobs ? "bento-tab-active" : ""}`}
          >
            Queue
          </a>
        </nav>
      </div>
    </header>
  );
}
