import React from "react";
import PagePlaceholder from "@/components/PagePlaceholder";
import { ShieldCheck } from "lucide-react";
import { t } from "@/lib/i18n";

export default function SafetyAssessment() {
  return (
    <PagePlaceholder
      icon={ShieldCheck}
      title={t("nav.safetyAssessment")}
      description="設定 TTC 上限、PET 上限與分析範圍，執行安全分析並檢視衝突地圖與統計。"
    />
  );
}