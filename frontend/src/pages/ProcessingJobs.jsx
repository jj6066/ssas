import React from "react";
import PagePlaceholder from "@/components/PagePlaceholder";
import { Cpu } from "lucide-react";
import { t } from "@/lib/i18n";

export default function ProcessingJobs() {
  return (
    <PagePlaceholder
      icon={Cpu}
      title={t("nav.jobs")}
      description="追蹤車輛偵測、軌跡追蹤與安全分析等處理作業的進度與狀態。"
    />
  );
}