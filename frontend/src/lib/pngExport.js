import html2canvas from "html2canvas";
import { reportDisabledAccount } from "./accountDisabled";

const safeFilename = (value) => `${String(value || "ai-ssas-export").replace(/[\\/:*?"<>|]+/g, "-")}.png`;

export function downloadCanvasAsPng(canvas, filename) {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (!blob) {
        reject(new Error("無法建立 PNG"));
        return;
      }
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = safeFilename(filename);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      resolve();
    }, "image/png");
  });
}

export async function exportElementAsPng(element, filename) {
  if (!element) throw new Error("找不到可匯出的圖形");
  await document.fonts?.ready;
  const canvas = await html2canvas(element, {
    backgroundColor: "#ffffff",
    scale: Math.min(2, Math.max(1, window.devicePixelRatio || 1)),
    useCORS: true,
    logging: false,
    ignoreElements: (node) => node?.getAttribute?.("data-export-ignore") === "true",
  });
  await downloadCanvasAsPng(canvas, filename);
}

export async function loadImageFromUrl(url) {
  const response = await fetch(url, { credentials: "same-origin" });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    if (new URL(url, window.location.href).origin === window.location.origin) reportDisabledAccount(response.status, data);
    throw new Error(data?.detail?.message || `影像載入失敗 (${response.status})`);
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  try {
    const image = new Image();
    image.src = objectUrl;
    await image.decode();
    return image;
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  }
}

export async function exportImageUrlAsPng(url, filename) {
  const image = await loadImageFromUrl(url);
  const canvas = document.createElement("canvas");
  canvas.width = image.naturalWidth;
  canvas.height = image.naturalHeight;
  canvas.getContext("2d").drawImage(image, 0, 0);
  await downloadCanvasAsPng(canvas, filename);
}
