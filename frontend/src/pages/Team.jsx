import React from "react";
import PagePlaceholder from "@/components/PagePlaceholder";
import { Users } from "lucide-react";
import { t } from "@/lib/i18n";

export default function Team() {
  return (
    <PagePlaceholder
      icon={Users}
      title={t("nav.team")}
      description="管理團隊成員與角色（擁有者、系統管理員、分析人員、檢視人員），邀請新成員加入專案。"
    />
  );
}