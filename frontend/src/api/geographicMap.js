import { api } from "./client";

export function svgFilename(siteName) {
  return `${siteName.replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_")}.svg`;
}

export async function getGeographicMap(siteId, signal) {
  const result = await api.request(`/api/sites/${encodeURIComponent(siteId)}/geographic-map`, {
    signal, cache: "no-store",
  });
  if (!result || result.site_id !== siteId || typeof result.site_name !== "string"
      || !result.site_name.trim() || typeof result.svg !== "string"
      || !(result.calibration_id === null || (typeof result.calibration_id === "string" && result.calibration_id.length > 0))
      || result.orientation !== "north-up" || !Array.isArray(result.warnings)
      || result.warnings.some((warning) => typeof warning !== "string")) {
    throw new Error("地理位置 API 回傳格式不完整，請聯絡後臺確認。");
  }
  return result;
}

export function geographicMapError(error) {
  return error.message || "無法載入地理位置圖，請稍後重試。";
}

export function validateGeographicSvg(svg) {
  const document = new DOMParser().parseFromString(svg, "image/svg+xml");
  if (document.doctype || Array.from(document.childNodes).some((node) => node.nodeType === 7)
      || document.querySelector("parsererror") || document.documentElement.localName !== "svg"
      || document.documentElement.namespaceURI !== "http://www.w3.org/2000/svg") {
    throw new Error("後臺回傳的 SVG 無法解析。");
  }
  // Downloads must also remain passive when opened as standalone SVG files.
  for (const node of Array.from(document.querySelectorAll("*"))) {
    if (["script", "foreignobject", "iframe", "object", "embed", "animate", "animatetransform", "set", "style"].includes(node.localName.toLowerCase())) {
      throw new Error("地圖包含不支援的主動內容。");
    }
    for (const attribute of Array.from(node.attributes)) {
      const name = attribute.localName.toLowerCase();
      if (name.startsWith("on") || name === "base"
          || (name === "href" && !attribute.value.startsWith("#")
            && !(node.localName === "a" && /^https?:\/\//i.test(attribute.value)))
          || Array.from(attribute.value.matchAll(/url\(([^)]*)\)/gi)).some((match) => !match[1].trim().replace(/^["']|["']$/g, "").startsWith("#"))) {
        throw new Error("地圖包含不支援的外部內容。");
      }
    }
  }
  return svg;
}
