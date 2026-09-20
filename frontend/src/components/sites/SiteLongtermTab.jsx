import React from "react";
import { FileBarChart, FolderKanban, ShieldCheck } from "lucide-react";

export default function SiteLongtermTab({ site }) {
  return <div className="space-y-5">
    <header className="rounded-xl border border-border bg-card p-5 shadow-soft"><div className="flex items-center gap-2"><ShieldCheck className="h-5 w-5 text-accent" /><h3 className="font-display text-lg font-bold">長期安全分析</h3></div><p className="mt-2 max-w-3xl text-sm leading-6 text-muted-foreground">僅聚合同一調查地點內已完成且版本資訊完整的專案結果，產生長期趨勢、衝突熱點、改善前後比較與改善建議。</p></header>
    <div className="rounded-xl border border-dashed border-border bg-muted/20 px-5 py-14 text-center"><FileBarChart className="mx-auto h-10 w-10 text-muted-foreground/35" /><h4 className="mt-4 font-display font-semibold">尚無可用的長期安全分析</h4><p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-muted-foreground">目前共有 {Number(site?.project_count || 0)} 個分析專案。需要至少一個完成且核准的 Project／Run，系統才會納入彙整；沒有資料時不顯示推測或示範數值。</p><div className="mx-auto mt-5 inline-flex items-center gap-2 rounded-full bg-card px-3 py-2 text-xs text-muted-foreground"><FolderKanban className="h-3.5 w-3.5" /> 等待已核准的分析結果</div></div>
  </div>;
}
