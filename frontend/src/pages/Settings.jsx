import React from "react";
import PagePlaceholder from "@/components/PagePlaceholder";
import { Settings as SettingsIcon } from "lucide-react";
import { t } from "@/lib/i18n";

export default function Settings() {
  return (
    <PagePlaceholder
      icon={SettingsIcon}
      title={t("nav.settings")}
      description="系統設定：單位系統、時區（Asia/Taipei）、預設地圖中心、API 整合與帳號管理。"
    />
  );
}