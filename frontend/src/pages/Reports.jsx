import React from "react";
import PagePlaceholder from "@/components/PagePlaceholder";
import { FileBarChart } from "lucide-react";
import { t } from "@/lib/i18n";

export default function Reports() {
  return (
    <PagePlaceholder
      icon={FileBarChart}
      title={t("nav.reports")}
      description="匯出分析報告，包含衝突統計、TTC／PET 分布與嚴重衝突摘要，可下載為 PDF 或 CSV。"
    />
  );
}