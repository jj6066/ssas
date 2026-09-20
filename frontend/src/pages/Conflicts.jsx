import React from "react";
import PagePlaceholder from "@/components/PagePlaceholder";
import { CarFront } from "lucide-react";
import { t } from "@/lib/i18n";

export default function Conflicts() {
  return (
    <PagePlaceholder
      icon={CarFront}
      title={t("nav.conflicts")}
      description="瀏覽交通衝突（追撞、變換車道、交叉），檢視 TTC、PET、MaxD、DeltaV 等指標與詳細資料。"
    />
  );
}