import React, { useRef } from "react";
import {
  ResponsiveContainer, AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, Legend,
} from "recharts";
import PngExportButton from "@/components/ui/PngExportButton";

const DATA = [
  { date: "01/10", 追撞: 6, 變換車道: 3, 交叉: 5 },
  { date: "02/15", 追撞: 5, 變換車道: 4, 交叉: 4 },
  { date: "03/20", 追撞: 7, 變換車道: 2, 交叉: 6 },
  { date: "05/12", 追撞: 8, 變換車道: 3, 交叉: 7 },
  { date: "08/25", 追撞: 4, 變換車道: 2, 交叉: 3 },
];

const TOOLTIP_STYLE = {
  background: "hsl(var(--card))",
  border: "1px solid hsl(var(--border))",
  borderRadius: 8,
  fontSize: 12,
};

export default function ConflictTrendChart() {
  const chartRef = useRef(null);
  return (
    <div ref={chartRef} className="rounded-xl border border-border bg-card p-5 shadow-soft">
      <div className="flex items-center justify-between">
        <h3 className="font-display text-base font-semibold">歷史衝突趨勢</h3>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">依分析日期</span>
          <PngExportButton targetRef={chartRef} filename="site-conflict-trend" />
        </div>
      </div>
      <div className="mt-4 h-64">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={DATA} margin={{ top: 4, right: 8, left: -16, bottom: 0 }}>
            <defs>
              <linearGradient id="gRear" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="hsl(var(--chart-2))" stopOpacity={0.5} />
                <stop offset="95%" stopColor="hsl(var(--chart-2))" stopOpacity={0.05} />
              </linearGradient>
              <linearGradient id="gLane" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="hsl(var(--chart-3))" stopOpacity={0.5} />
                <stop offset="95%" stopColor="hsl(var(--chart-3))" stopOpacity={0.05} />
              </linearGradient>
              <linearGradient id="gCross" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="hsl(var(--chart-5))" stopOpacity={0.5} />
                <stop offset="95%" stopColor="hsl(var(--chart-5))" stopOpacity={0.05} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" vertical={false} />
            <XAxis dataKey="date" tick={{ fontSize: 12 }} stroke="hsl(var(--muted-foreground))" />
            <YAxis tick={{ fontSize: 12 }} stroke="hsl(var(--muted-foreground))" />
            <Tooltip contentStyle={TOOLTIP_STYLE} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Area type="monotone" dataKey="追撞" stackId="1" stroke="hsl(var(--chart-2))" fill="url(#gRear)" />
            <Area type="monotone" dataKey="變換車道" stackId="1" stroke="hsl(var(--chart-3))" fill="url(#gLane)" />
            <Area type="monotone" dataKey="交叉" stackId="1" stroke="hsl(var(--chart-5))" fill="url(#gCross)" />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
