import React, { useRef } from "react";
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend,
} from "recharts";
import PngExportButton from "@/components/ui/PngExportButton";

const INDICATORS = [
  { name: "TTC", en: "Time to Collision", avg: "2.1s", critical: 6, threshold: "≤ 1.5s" },
  { name: "PET", en: "Post-Encroachment Time", avg: "1.8s", critical: 4, threshold: "≤ 1.0s" },
  { name: "MaxD", en: "Maximum Deceleration", avg: "3.4 m/s²", critical: 5, threshold: "≥ 4.0" },
  { name: "DeltaV", en: "DeltaV", avg: "3.2 m/s", critical: 3, threshold: "≥ 5.0" },
];

const DIST = [
  { indicator: "TTC", 一般: 31, 臨界: 6 },
  { indicator: "PET", 一般: 33, 臨界: 4 },
  { indicator: "MaxD", 一般: 32, 臨界: 5 },
  { indicator: "DeltaV", 一般: 34, 臨界: 3 },
];

const TOOLTIP_STYLE = {
  background: "hsl(var(--card))",
  border: "1px solid hsl(var(--border))",
  borderRadius: 8,
  fontSize: 12,
};

export default function SurrogateStats() {
  const chartRef = useRef(null);
  return (
    <div ref={chartRef} className="rounded-xl border border-border bg-card p-5 shadow-soft">
      <div className="flex items-center justify-between">
        <h3 className="font-display text-base font-semibold">交通替代方案指標統計</h3>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">Surrogate Safety</span>
          <PngExportButton targetRef={chartRef} filename="site-surrogate-safety-statistics" />
        </div>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {INDICATORS.map((i) => (
          <div key={i.name} className="rounded-lg border border-border bg-secondary/30 p-3">
            <div className="flex items-baseline justify-between">
              <span className="font-display text-sm font-bold">{i.name}</span>
              <span className="text-xs font-medium text-destructive">{i.critical} 臨界</span>
            </div>
            <p className="mt-1 text-[11px] text-muted-foreground">{i.en}</p>
            <div className="mt-2 flex items-baseline gap-1.5">
              <span className="text-lg font-bold font-display">{i.avg}</span>
              <span className="text-[11px] text-muted-foreground">平均</span>
            </div>
            <p className="mt-1 text-[11px] text-muted-foreground">門檻 {i.threshold}</p>
          </div>
        ))}
      </div>

      <div className="mt-4 h-44">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={DIST} margin={{ top: 4, right: 8, left: -16, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" vertical={false} />
            <XAxis dataKey="indicator" tick={{ fontSize: 12 }} stroke="hsl(var(--muted-foreground))" />
            <YAxis tick={{ fontSize: 12 }} stroke="hsl(var(--muted-foreground))" />
            <Tooltip contentStyle={TOOLTIP_STYLE} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="一般" stackId="a" fill="hsl(var(--chart-2))" />
            <Bar dataKey="臨界" stackId="a" fill="hsl(var(--chart-5))" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
