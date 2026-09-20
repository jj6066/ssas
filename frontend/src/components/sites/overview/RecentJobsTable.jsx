import React from "react";
import { cn } from "@/lib/utils";

const JOBS = [
  { name: "2026/08/25 上午尖峰", date: "2026/08/25", range: "07:00–09:00", status: "完成", conflicts: 9, severe: 2, ttc: "2.1" },
  { name: "2026/08/18 下午尖峰", date: "2026/08/18", range: "17:00–19:00", status: "尚未分析", conflicts: "—", severe: "—", ttc: "—" },
  { name: "2026/05/12 改善前", date: "2026/05/12", range: "07:00–09:00", status: "完成", conflicts: 18, severe: 5, ttc: "1.6" },
  { name: "2026/03/20 下午尖峰", date: "2026/03/20", range: "17:00–19:00", status: "完成", conflicts: 15, severe: 4, ttc: "1.9" },
];

const HEADERS = ["專案名稱", "拍攝日期", "觀測時段", "交通衝突數", "高風險事件", "TTC 平均", "狀態"];

export default function RecentJobsTable() {
  return (
    <div className="rounded-xl border border-border bg-card shadow-soft overflow-hidden">
      <div className="px-5 py-4 border-b border-border">
        <h3 className="font-display text-base font-semibold">最近分析作業</h3>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-secondary/60 text-xs text-muted-foreground">
            <tr>
              {HEADERS.map((h) => (
                <th key={h} className="px-4 py-2.5 text-left font-medium">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {JOBS.map((j) => (
              <tr key={j.name} className="border-t border-border hover:bg-muted/40">
                <td className="px-4 py-3 font-medium">{j.name}</td>
                <td className="px-4 py-3">{j.date}</td>
                <td className="px-4 py-3">{j.range}</td>
                <td className="px-4 py-3">{j.conflicts}</td>
                <td className="px-4 py-3">{j.severe}</td>
                <td className="px-4 py-3">{j.ttc}</td>
                <td className="px-4 py-3"><StatusBadge status={j.status} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function StatusBadge({ status }) {
  const done = status === "完成";
  return (
    <span className={cn("rounded-full px-2 py-0.5 text-xs font-medium", done ? "bg-chart-4/15 text-chart-4" : "bg-muted text-muted-foreground")}>
      {status}
    </span>
  );
}