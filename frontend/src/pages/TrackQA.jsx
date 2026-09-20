import React from "react";
import PagePlaceholder from "@/components/PagePlaceholder";
import { Activity } from "lucide-react";
import { t } from "@/lib/i18n";

export default function TrackQA() {
  return (
    <PagePlaceholder
      icon={Activity}
      title={t("nav.trackQa")}
      description="軌跡品質檢查：檢視 ID 切換、軌跡中斷、速度異常等警示，並執行標記、分割、合併或刪除。"
    />
  );
}