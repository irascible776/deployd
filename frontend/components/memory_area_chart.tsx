"use client";

import { useId } from "react";
import {
  EnvironmentMemoryHistoryPoint,
  buildSmoothSplinePath,
} from "@/lib/ghostship_api";

interface MemoryAreaChartProps {
  points: EnvironmentMemoryHistoryPoint[];
  compact?: boolean;
  memoryLimitMib?: number;
}

export function MemoryAreaChart({
  points,
  compact = false,
  memoryLimitMib,
}: MemoryAreaChartProps) {
  const gradientId = useId().replace(/:/g, "");

  if (points.length < 2) {
    return (
      <div
        className={`bento-inset flex items-center justify-center px-4 text-xs text-muted ${
          compact ? "h-16" : "h-36"
        }`}
      >
        Memory history unavailable yet
      </div>
    );
  }

  const width = compact ? 380 : 520;
  const height = compact ? 70 : 150;
  const padX = compact ? 2 : 24;
  const padTop = compact ? 8 : 16;
  const padBottom = compact ? 6 : 26;
  const plotWidth = width - padX * 2;
  const plotHeight = height - padTop - padBottom;

  const maxObserved = Math.max(...points.map((point) => point.memory_mib), 1);
  const ceiling =
    memoryLimitMib && memoryLimitMib > maxObserved * 4
      ? maxObserved * 1.4
      : Math.max(maxObserved * 1.25, 16);

  const coords = points.map((point, index) => ({
    x: padX + (index / Math.max(1, points.length - 1)) * plotWidth,
    y: padTop + plotHeight - Math.min(1, point.memory_mib / ceiling) * plotHeight,
  }));

  const linePath = buildSmoothSplinePath(coords);
  const baselineY = padTop + plotHeight;
  const areaPath = `${linePath} L${coords[coords.length - 1].x.toFixed(1)},${baselineY.toFixed(1)} L${coords[0].x.toFixed(1)},${baselineY.toFixed(1)} Z`;
  const peakLabel = `${Math.round(ceiling)} MiB`;

  return (
    <div className="w-full overflow-x-auto">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className={compact ? "h-16 w-full" : "h-36 w-full"}
        role="img"
        aria-label="Memory usage over the last 30 minutes"
      >
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#84cfc5" stopOpacity="0.34" />
            <stop offset="100%" stopColor="#84cfc5" stopOpacity="0" />
          </linearGradient>
        </defs>
        <path d={areaPath} fill={`url(#${gradientId})`} />
        <path
          d={linePath}
          fill="none"
          stroke="#84cfc5"
          strokeWidth={compact ? 2.2 : 2.6}
          strokeLinecap="round"
        />
        {!compact && (
          <>
            <text x={padX} y={padTop + 2} fontSize="12" fill="#8ea5ad">
              {peakLabel}
            </text>
            <text x={padX} y={height - 6} fontSize="12" fill="#8ea5ad">
              30m ago
            </text>
            <text x={width - padX - 28} y={height - 6} fontSize="12" fill="#8ea5ad">
              now
            </text>
          </>
        )}
      </svg>
    </div>
  );
}

