import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { loadGoogleMaps } from "@/lib/googleMaps";

const TAIWAN_CENTER = { lat: 23.7, lng: 121.0 };

export default function SiteMap({ sites, onSelect, focusSiteId = null, focusSequence = 0, className = "" }) {
  const navigate = useNavigate();
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const markerByIdRef = useRef(new Map());
  const overlaysRef = useRef([]);
  const callbacksRef = useRef({ onSelect, navigate });
  const focusSiteIdRef = useRef(focusSiteId);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const points = sites.filter((site) => typeof site.latitude === "number" && typeof site.longitude === "number");
  callbacksRef.current = { onSelect, navigate };
  focusSiteIdRef.current = focusSiteId;

  useEffect(() => {
    if (!focusSiteId || !mapRef.current) return;
    const marker = markerByIdRef.current.get(focusSiteId);
    if (!marker) return;
    markerByIdRef.current.forEach((item, id) => {
      item.setOpacity(id === focusSiteId ? 1 : 0.72);
      item.setZIndex(id === focusSiteId ? 20 : 1);
    });
    mapRef.current.panTo(marker.getPosition());
    if ((mapRef.current.getZoom() || 0) < 17) mapRef.current.setZoom(17);
  }, [focusSequence, focusSiteId]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    loadGoogleMaps().then((maps) => {
      if (cancelled || !containerRef.current) return;
      setError("");
      if (!mapRef.current) mapRef.current = new maps.Map(containerRef.current, { center: TAIWAN_CENTER, zoom: 7, mapTypeControl: false, streetViewControl: false, fullscreenControl: true });
      overlaysRef.current.forEach((overlay) => overlay.setMap?.(null));
      overlaysRef.current = [];
      markerByIdRef.current.clear();
      const bounds = new maps.LatLngBounds();
      points.forEach((site) => {
        const position = { lat: site.latitude, lng: site.longitude };
        bounds.extend(position);
        const marker = new maps.Marker({ map: mapRef.current, position, title: site.name });
        const content = document.createElement("div");
        content.className = "ssas-map-popup";
        const title = document.createElement("strong");
        title.textContent = site.name;
        const detail = document.createElement("p");
        detail.textContent = site.address || "地址尚未設定";
        const coords = document.createElement("p");
        coords.textContent = `${site.latitude.toFixed(6)}, ${site.longitude.toFixed(6)}`;
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = "進入地點";
        button.className = "ssas-map-enter";
        button.addEventListener("click", () => callbacksRef.current.navigate(`/sites/${site.id}`));
        content.append(title, detail, coords, button);
        const info = new maps.InfoWindow({ content });
        marker.addListener("click", () => { callbacksRef.current.onSelect?.(site); info.open({ map: mapRef.current, anchor: marker }); });
        markerByIdRef.current.set(site.id, marker);
        overlaysRef.current.push(marker, info);
      });
      if (points.length === 1) { mapRef.current.setCenter(bounds.getCenter()); mapRef.current.setZoom(17); }
      else if (points.length > 1) mapRef.current.fitBounds(bounds, 48);
      else { mapRef.current.setCenter(TAIWAN_CENTER); mapRef.current.setZoom(7); }
      const requestedMarker = markerByIdRef.current.get(focusSiteIdRef.current);
      if (requestedMarker) {
        markerByIdRef.current.forEach((item, id) => {
          item.setOpacity(id === focusSiteIdRef.current ? 1 : 0.72);
          item.setZIndex(id === focusSiteIdRef.current ? 20 : 1);
        });
        mapRef.current.panTo(requestedMarker.getPosition());
        if ((mapRef.current.getZoom() || 0) < 17) mapRef.current.setZoom(17);
      }
      setLoading(false);
    }).catch((reason) => { if (!cancelled) { setError(reason.message); setLoading(false); } });
    return () => { cancelled = true; };
  }, [sites]);

  return <div className={cn("relative h-[600px] w-full overflow-hidden rounded-xl border border-border bg-muted/20 shadow-soft", className)}>
    <div ref={containerRef} className="h-full w-full" />
    {loading && <div className="absolute inset-0 z-10 flex items-center justify-center bg-card/80"><Loader2 className="h-6 w-6 animate-spin text-primary" /></div>}
    {error && <div className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-card px-6 text-center"><AlertTriangle className="h-7 w-7 text-destructive" /><p className="mt-3 text-sm font-semibold">Google Maps 無法顯示</p><p className="mt-1 max-w-md text-xs leading-5 text-muted-foreground">{error}</p></div>}
  </div>;
}
