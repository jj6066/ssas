import React from "react";
import PagePlaceholder from "@/components/PagePlaceholder";
import { GitCompare } from "lucide-react";
import { t } from "@/lib/i18n";

export default function Comparison() {
  return (
    <PagePlaceholder
      icon={GitCompare}
      title={t("nav.comparison")}
      description="比較改善前後、上午尖峰／下午尖峰、平日／假日或不同管制方案之衝突指標差異。"
    />
  );
}