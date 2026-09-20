import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, Loader2 } from "lucide-react";
import { loadGoogleMaps } from "@/lib/googleMaps";

const COLORS = { lt: "#2563eb", rt: "#7c3aed", lb: "#ea580c", rb: "#dc2626" };
const SHORTCUTS = { q: "lt", e: "rt", z: "lb", c: "rb" };

export default function GoogleMapPicker({ center, siteLocation, siteName, points, selected, onSelect, onChange }) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const markersRef = useRef([]);
  const siteMarkerRef = useRef(null);
  const siteInfoRef = useRef(null);
  const shortcutControlRef = useRef(null);
  const fitSignatureRef = useRef("");
  const callbacksRef = useRef({ selected, onSelect, onChange });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  callbacksRef.current = { selected, onSelect, onChange };

  useEffect(() => {
    const handleShortcut = (event) => {
      const target = event.target;
      if (event.ctrlKey || event.metaKey || event.altKey || target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement || target?.isContentEditable) return;
      const point = SHORTCUTS[event.key.toLowerCase()];
      if (!point) return;
      event.preventDefault();
      callbacksRef.current.onSelect(point);
    };
    document.addEventListener("keydown", handleShortcut);
    return () => document.removeEventListener("keydown", handleShortcut);
  }, []);

  useEffect(() => {
    let cancelled = false;
    loadGoogleMaps().then((maps) => {
      if (cancelled || !containerRef.current) return;
      if (!mapRef.current) {
        mapRef.current = new maps.Map(containerRef.current, {
          center, zoom: 19, mapTypeId: "satellite", mapTypeControl: true,
          streetViewControl: true, fullscreenControl: true, rotateControl: true,
          heading: 0, tilt: 0, headingInteractionEnabled: true, tiltInteractionEnabled: true,
          renderingType: maps.RenderingType?.VECTOR,
        });
        mapRef.current.addListener("click", (event) => callbacksRef.current.onChange(callbacksRef.current.selected, { lat: event.latLng.lat(), lng: event.latLng.lng() }));
        const shortcutControl = document.createElement("div");
        shortcutControl.className = "m-2 flex overflow-hidden rounded-md border border-slate-300 bg-white shadow";
        shortcutControl.title = "控制點快捷鍵：Q=LT、E=RT、Z=LB、C=RB";
        Object.entries(SHORTCUTS).forEach(([shortcut, key]) => {
          const button = document.createElement("button");
          button.type = "button";
          button.dataset.point = key;
          button.className = "border-r border-slate-200 px-2 py-1.5 text-xs font-bold text-slate-700 last:border-r-0";
          button.textContent = `${shortcut} ${key.toUpperCase()}`;
          button.addEventListener("click", () => callbacksRef.current.onSelect(key));
          shortcutControl.appendChild(button);
        });
        mapRef.current.controls[maps.ControlPosition.TOP_LEFT].push(shortcutControl);
        shortcutControlRef.current = shortcutControl;

        const rotationControl = document.createElement("div");
        rotationControl.className = "m-2 w-44 rounded-lg border border-slate-300 bg-white p-2.5 text-slate-800 shadow";
        const rotationHeader = document.createElement("div");
        rotationHeader.className = "flex items-center justify-between text-[10px] font-semibold";
        const rotationTitle = document.createElement("span");
        rotationTitle.textContent = "地圖旋轉角度";
        const rotationValue = document.createElement("span");
        rotationValue.className = "font-mono text-blue-700";
        rotationValue.textContent = "0°";
        rotationHeader.append(rotationTitle, rotationValue);
        const rotationRange = document.createElement("input");
        rotationRange.type = "range";
        rotationRange.min = "0";
        rotationRange.max = "359";
        rotationRange.step = "1";
        rotationRange.value = "0";
        rotationRange.className = "mt-2 w-full accent-blue-700";
        rotationRange.setAttribute("aria-label", "地圖旋轉角度");
        const applyHeading = (value) => {
          const next = ((Number(value) % 360) + 360) % 360;
          mapRef.current?.setHeading(next);
          rotationRange.value = String(Math.round(next));
          rotationValue.textContent = `${Math.round(next)}°`;
        };
        rotationRange.addEventListener("input", (event) => applyHeading(event.target.value));
        const rotationButtons = document.createElement("div");
        rotationButtons.className = "mt-1.5 grid grid-cols-3 gap-1";
        [["−15°", -15], ["正北", 0], ["+15°", 15]].forEach(([label, amount]) => {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "rounded bg-slate-100 px-1 py-1 text-[10px] font-semibold hover:bg-slate-200";
          button.textContent = label;
          button.addEventListener("click", () => applyHeading(amount === 0 ? 0 : (mapRef.current?.getHeading() || 0) + amount));
          rotationButtons.appendChild(button);
        });
        rotationControl.append(rotationHeader, rotationRange, rotationButtons);
        mapRef.current.addListener("heading_changed", () => {
          const current = Math.round(mapRef.current?.getHeading() || 0);
          rotationRange.value = String(current);
          rotationValue.textContent = `${current}°`;
        });
        mapRef.current.controls[maps.ControlPosition.LEFT_BOTTOM].push(rotationControl);
      }
      mapRef.current.setCenter(center);
      siteMarkerRef.current?.setMap(null);
      siteInfoRef.current?.close();
      if (siteLocation) {
        const siteMarker = new maps.Marker({
          map: mapRef.current,
          position: siteLocation,
          draggable: false,
          clickable: true,
          title: `地點中心：${siteName || "未命名地點"}`,
          zIndex: 1,
          label: { text: "S", color: "white", fontSize: "9px", fontWeight: "700" },
          icon: { path: maps.SymbolPath.CIRCLE, fillColor: "#0891b2", fillOpacity: 1, strokeColor: "white", strokeWeight: 2, scale: 8 },
        });
        const content = document.createElement("div");
        const title = document.createElement("strong");
        title.textContent = siteName || "地點中心";
        const coordinates = document.createElement("p");
        coordinates.textContent = `${siteLocation.lat.toFixed(6)}, ${siteLocation.lng.toFixed(6)}`;
        coordinates.className = "mt-1 font-mono text-xs";
        content.append(title, coordinates);
        const siteInfo = new maps.InfoWindow({ content });
        siteMarker.addListener("click", () => siteInfo.open({ map: mapRef.current, anchor: siteMarker }));
        siteMarkerRef.current = siteMarker;
        siteInfoRef.current = siteInfo;
      }
      markersRef.current.forEach((marker) => marker.setMap(null));
      markersRef.current = Object.entries(points).flatMap(([key, point]) => {
        if (typeof point.lat !== "number" || typeof point.lng !== "number") return [];
        const marker = new maps.Marker({
          map: mapRef.current,
          position: { lat: point.lat, lng: point.lng },
          draggable: true,
          zIndex: 10,
          title: key.toUpperCase(),
          label: { text: `${key.toUpperCase()}E`, color: "white", fontSize: "8px", fontWeight: "700" },
          icon: { path: maps.SymbolPath.CIRCLE, fillColor: COLORS[key], fillOpacity: 1, strokeColor: "white", strokeWeight: selected === key ? 3 : 2, scale: selected === key ? 10 : 8 },
        });
        marker.addListener("click", () => callbacksRef.current.onSelect(key));
        marker.addListener("dragend", (event) => callbacksRef.current.onChange(key, { lat: event.latLng.lat(), lng: event.latLng.lng() }));
        return [marker];
      });
      const visiblePoints = Object.entries(points).filter(([, point]) =>
        typeof point.lat === "number" && Number.isFinite(point.lat) &&
        typeof point.lng === "number" && Number.isFinite(point.lng)
      );
      const fitSignature = visiblePoints
        .map(([key, point]) => `${key}:${point.lat.toFixed(8)},${point.lng.toFixed(8)}`)
        .join("|");
      if (visiblePoints.length >= 2 && fitSignature !== fitSignatureRef.current) {
        const bounds = new maps.LatLngBounds();
        visiblePoints.forEach(([, point]) => bounds.extend({ lat: point.lat, lng: point.lng }));
        mapRef.current.fitBounds(bounds, { top: 76, right: 44, bottom: 132, left: 44 });
        fitSignatureRef.current = fitSignature;
      }
      shortcutControlRef.current?.querySelectorAll("button").forEach((button) => {
        const active = button.dataset.point === selected;
        button.style.backgroundColor = active ? COLORS[selected] : "white";
        button.style.color = active ? "white" : "#334155";
      });
      setError(""); setLoading(false);
    }).catch((reason) => { if (!cancelled) { setError(reason.message); setLoading(false); } });
    return () => { cancelled = true; };
  }, [center, points, selected, siteLocation, siteName]);

  return <div className="relative h-full w-full bg-muted/20"><div ref={containerRef} className="h-full w-full" />
    {loading && <div className="absolute inset-0 z-10 flex items-center justify-center bg-card/80"><Loader2 className="h-6 w-6 animate-spin" /></div>}{error && <div className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-card p-6 text-center"><AlertTriangle className="h-7 w-7 text-destructive" /><p className="mt-3 text-sm font-semibold">Google Maps 無法顯示</p><p className="mt-1 text-xs text-muted-foreground">{error}</p></div>}</div>;
}
