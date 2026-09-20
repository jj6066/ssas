import React from "react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

export function createEmptySiteProperties() {
  return {
    name: "",
    roadType: "intersection",
    latitude: "",
    longitude: "",
    cameraName: "路側相機",
    resolutionWidth: "1920",
    resolutionHeight: "1080",
    installationPosition: "",
    viewDirection: "",
    lens: "",
    dataPurpose: "",
    notes: "",
  };
}

export function siteToProperties(site) {
  return {
    name: site?.name || "",
    roadType: site?.road_type || "intersection",
    latitude: site?.latitude ?? "",
    longitude: site?.longitude ?? "",
    cameraName: site?.camera_name || "路側相機",
    resolutionWidth: site?.camera_resolution_width ?? "",
    resolutionHeight: site?.camera_resolution_height ?? "",
    installationPosition: site?.camera_installation_position || "",
    viewDirection: site?.camera_view_direction || "",
    lens: site?.camera_lens || "",
    dataPurpose: site?.data_purpose || "",
    notes: site?.notes || "",
  };
}

export function validateSiteProperties(form) {
  if (!form.name.trim()) return "請填寫地點名稱";
  const hasLatitude = String(form.latitude).trim() !== "";
  const hasLongitude = String(form.longitude).trim() !== "";
  if (hasLatitude !== hasLongitude) return "緯度與經度必須同時填寫或同時留空";
  if (hasLatitude) {
    const latitude = Number(form.latitude);
    const longitude = Number(form.longitude);
    if (!Number.isFinite(latitude) || latitude < -90 || latitude > 90) return "緯度必須介於 -90 到 90";
    if (!Number.isFinite(longitude) || longitude < -180 || longitude > 180) return "經度必須介於 -180 到 180";
  }
  for (const [value, label] of [[form.resolutionWidth, "影像寬度"], [form.resolutionHeight, "影像高度"]]) {
    if (String(value).trim() !== "" && (!Number.isInteger(Number(value)) || Number(value) <= 0 || Number(value) > 32768)) {
      return `${label}必須是 1 到 32768 的整數`;
    }
  }
  return "";
}

export function sitePropertiesPayload(form, { clearEmptyNumbers = false } = {}) {
  const optionalNumber = (value) => String(value).trim() === "" ? (clearEmptyNumbers ? null : undefined) : Number(value);
  return {
    name: form.name.trim(),
    road_type: form.roadType,
    latitude: optionalNumber(form.latitude),
    longitude: optionalNumber(form.longitude),
    camera_name: form.cameraName.trim() || "路側相機",
    camera_resolution_width: optionalNumber(form.resolutionWidth),
    camera_resolution_height: optionalNumber(form.resolutionHeight),
    camera_installation_position: form.installationPosition.trim(),
    camera_view_direction: form.viewDirection.trim(),
    camera_lens: form.lens.trim(),
    data_purpose: form.dataPurpose.trim(),
    notes: form.notes.trim(),
  };
}

export default function SitePropertiesFields({ form, onChange, disabled = false }) {
  const update = (key) => (event) => onChange({ ...form, [key]: event.target.value });
  return (
    <fieldset disabled={disabled} className="space-y-5 disabled:opacity-75">
      <p className="text-xs font-semibold text-primary">基本資料</p>
      <div className="space-y-2">
        <Label>地點名稱 *</Label>
        <Input value={form.name} onChange={update("name")} placeholder="例如：民族路 × 九如路" maxLength={160} required />
      </div>
      <div className="space-y-2">
        <Label>道路型態</Label>
        <select value={form.roadType} onChange={update("roadType")} className="h-10 w-full rounded-md border border-input bg-card px-3 text-sm">
          <option value="intersection">路口</option>
          <option value="road_section">路段</option>
          <option value="roundabout">圓環</option>
          <option value="other">其他</option>
        </select>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div className="space-y-2">
          <Label>緯度（WGS84）</Label>
          <Input type="number" min="-90" max="90" step="any" value={form.latitude} onChange={update("latitude")} />
        </div>
        <div className="space-y-2">
          <Label>經度（WGS84）</Label>
          <Input type="number" min="-180" max="180" step="any" value={form.longitude} onChange={update("longitude")} />
        </div>
      </div>
      <p className="border-t border-border pt-4 text-xs font-semibold text-primary">主要相機</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-2 sm:col-span-2"><Label>相機名稱</Label><Input value={form.cameraName} onChange={update("cameraName")} maxLength={160} /></div>
        <div className="space-y-2"><Label>影像寬度（px）</Label><Input type="number" min="1" max="32768" value={form.resolutionWidth} onChange={update("resolutionWidth")} placeholder="3840" /></div>
        <div className="space-y-2"><Label>影像高度（px）</Label><Input type="number" min="1" max="32768" value={form.resolutionHeight} onChange={update("resolutionHeight")} placeholder="2160" /></div>
        <div className="space-y-2"><Label>架設位置</Label><Input value={form.installationPosition} onChange={update("installationPosition")} placeholder="路口東北角屋頂" maxLength={500} /></div>
        <div className="space-y-2"><Label>拍攝方向</Label><Input value={form.viewDirection} onChange={update("viewDirection")} placeholder="朝西南" maxLength={200} /></div>
        <div className="space-y-2 sm:col-span-2"><Label>鏡頭</Label><Input value={form.lens} onChange={update("lens")} placeholder="型號或焦段" maxLength={200} /></div>
      </div>
      <div className="space-y-2"><Label>資料用途</Label><Input value={form.dataPurpose} onChange={update("dataPurpose")} placeholder="事故熱點改善前後比較" maxLength={1000} /></div>
      <div className="space-y-2">
        <Label>備註</Label>
        <Textarea value={form.notes} onChange={update("notes")} rows={3} placeholder="調查目的、範圍或現場條件..." maxLength={4000} />
      </div>
    </fieldset>
  );
}
