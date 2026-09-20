import { api } from "@/api/client";

let loaderPromise;

export function loadGoogleMaps() {
  if (window.google?.maps) return Promise.resolve(window.google.maps);
  if (loaderPromise) return loaderPromise;
  loaderPromise = api.request("/api/config/maps").then(({ api_key: key }) => new Promise((resolve, reject) => {
    const callback = `__ssasGoogleMapsReady_${Date.now()}`;
    window[callback] = () => {
      delete window[callback];
      resolve(window.google.maps);
    };
    const script = document.createElement("script");
    script.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(key)}&callback=${callback}&v=weekly&language=zh-TW&region=TW`;
    script.async = true;
    script.onerror = () => {
      delete window[callback];
      loaderPromise = undefined;
      reject(new Error("Google Maps 載入失敗，請檢查 API key、網路及網域限制。"));
    };
    document.head.appendChild(script);
  }));
  return loaderPromise;
}
