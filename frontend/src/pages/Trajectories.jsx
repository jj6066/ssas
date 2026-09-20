import React from "react";
import PagePlaceholder from "@/components/PagePlaceholder";
import { Spline } from "lucide-react";
import { t } from "@/lib/i18n";

export default function Trajectories() {
  return (
    <PagePlaceholder
      icon={Spline}
      title={t("nav.trajectories")}
      description="瀏覽車輛軌跡（Vehicle Trajectory），檢視速度、加速度與行進路徑。"
    />
  );
}