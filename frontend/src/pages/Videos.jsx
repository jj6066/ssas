import React from "react";
import PagePlaceholder from "@/components/PagePlaceholder";
import { Film } from "lucide-react";
import { t } from "@/lib/i18n";

export default function Videos() {
  return (
    <PagePlaceholder
      icon={Film}
      title={t("nav.videos")}
      description="上傳與管理調查影片資料，檢視影片長度、解析度與所屬調查地點。"
    />
  );
}