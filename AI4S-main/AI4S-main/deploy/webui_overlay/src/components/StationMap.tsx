/**
 * 充电站地图可视化（AI4S overlay 新增，非 nanobot 官方文件）。
 *
 * 在 StationCards 卡片上方渲染 Leaflet 地图，标注四类要素：
 * - 出发地（绿色「起」）与目的地（红色「终」），两点间画虚线示意行程方向；
 * - 无行程上下文时的锚点参考位置（灰色「点」）；
 * - 推荐充电站（蓝色数字标记，与卡片编号一一对应；选中站变绿放大）；
 * - 周边其余充电站（小绿点弱化展示，悬停看站名，不参与视野计算）。
 *
 * 行程模式下默认视野聚焦充电站群（避免长行程把站点标记压到重叠），
 * 右上角提供「站点/全程」视角切换。
 *
 * 底图用高德栅格瓦片（免 Key）：站点坐标来自高德 POI（GCJ-02），
 * 与高德瓦片同坐标系，直接渲染无偏移、无需坐标转换。
 */

import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

import { cn } from "@/lib/utils";

export interface MapPoint {
  name: string;
  latitude: number;
  longitude: number;
}

/** label：地图标记文字（与卡片编号对应，如 "1"）。 */
export interface StationMarker extends MapPoint {
  label: string;
}

interface StationMapProps {
  origin?: MapPoint;
  destination?: MapPoint;
  anchor?: MapPoint;
  stations: StationMarker[];
  /** 周边其余充电站（非推荐），小绿点弱化展示。 */
  nearby?: MapPoint[];
  /** 选中的站名 → 对应标记高亮。 */
  selected?: string | null;
  className?: string;
}

/** 高德栅格瓦片（GCJ-02，与高德 POI 站点坐标同系，免 JS API Key）。 */
const AMAP_TILE_URL =
  "https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}";

/** 圆形徽标 divIcon（无默认图片资源依赖，构建器友好）。 */
function badgeIcon(label: string, bg: string, size: number): L.DivIcon {
  return L.divIcon({
    className: "",
    html:
      `<div style="width:${size}px;height:${size}px;border-radius:9999px;` +
      `background:${bg};border:2px solid #fff;` +
      "box-shadow:0 1px 5px rgba(0,0,0,.45);display:flex;align-items:center;" +
      "justify-content:center;color:#fff;font-weight:700;" +
      `font-size:${Math.round(size * 0.44)}px;line-height:1;">${label}</div>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });
}

export function StationMap({
  origin,
  destination,
  anchor,
  stations,
  nearby,
  selected,
  className,
}: StationMapProps) {
  const divRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);
  const boundsKeyRef = useRef<string>("");
  // 默认聚焦站点群（行程起终点相距远时站点标记会挤在一起），可切换看全程
  const [view, setView] = useState<"stations" | "all">("stations");
  const canToggle = stations.length > 0 && (!!origin || !!destination);

  // 初始化地图（仅一次）；支持拖拽与触屏双指捏合（Leaflet 默认）；
  // 关闭滚轮缩放避免劫持聊天区滚动，但触控板双指捏合（wheel + ctrlKey）
  // 和 Ctrl/⌘+滚轮由下方自定义 wheel 监听接管缩放
  useEffect(() => {
    if (!divRef.current || mapRef.current) return;
    const container = divRef.current;
    const map = L.map(container, {
      zoomControl: true,
      attributionControl: false,
      scrollWheelZoom: false,
      zoomSnap: 0.25,
    });
    L.tileLayer(AMAP_TILE_URL, {
      subdomains: ["1", "2", "3", "4"],
      maxZoom: 18,
    }).addTo(map);
    layerRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;
    const onWheel = (e: WheelEvent) => {
      // 触控板捏合手势在浏览器中表现为 ctrlKey=true 的 wheel 事件
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const next = Math.min(
        18,
        Math.max(3, map.getZoom() - e.deltaY * 0.02),
      );
      map.setZoomAround(map.mouseEventToContainerPoint(e), next);
    };
    container.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      container.removeEventListener("wheel", onWheel);
      map.remove();
      mapRef.current = null;
      layerRef.current = null;
    };
  }, []);

  // 同步标记：起点/终点/锚点/充电站；点位集合变化时才重新 fitBounds
  useEffect(() => {
    const map = mapRef.current;
    const layer = layerRef.current;
    if (!map || !layer) return;
    layer.clearLayers();
    const pts: L.LatLngTuple[] = [];
    const stationPts: L.LatLngTuple[] = [];

    const addBadge = (
      point: MapPoint,
      label: string,
      bg: string,
      size: number,
      permanentTip: boolean,
    ) => {
      const ll: L.LatLngTuple = [point.latitude, point.longitude];
      pts.push(ll);
      L.marker(ll, { icon: badgeIcon(label, bg, size), zIndexOffset: size })
        .bindTooltip(point.name, {
          permanent: permanentTip,
          direction: "top",
          offset: [0, -size / 2 - 2],
          opacity: 0.9,
        })
        .addTo(layer);
    };

    if (origin && destination) {
      // 行程方向虚线示意（直线，非真实路径）
      L.polyline(
        [
          [origin.latitude, origin.longitude],
          [destination.latitude, destination.longitude],
        ],
        { color: "#64748b", weight: 2, dashArray: "6 6", opacity: 0.7 },
      ).addTo(layer);
    }
    // 周边其余充电站：小绿点弱化展示，悬停看站名；
    // 不计入 pts/stationPts，不影响 fitBounds 视野
    (nearby ?? []).forEach((st) => {
      L.circleMarker([st.latitude, st.longitude], {
        radius: 5,
        color: "#ffffff",
        weight: 1.5,
        fillColor: "#10b981",
        fillOpacity: 0.85,
      })
        .bindTooltip(st.name, { direction: "top", offset: [0, -6], opacity: 0.9 })
        .addTo(layer);
    });
    stations.forEach((st) => {
      const isSelected = selected === st.name;
      stationPts.push([st.latitude, st.longitude]);
      addBadge(
        st,
        st.label,
        isSelected ? "#059669" : "#2563eb",
        isSelected ? 30 : 24,
        false,
      );
    });
    if (origin) addBadge(origin, "起", "#059669", 28, true);
    if (destination) addBadge(destination, "终", "#dc2626", 28, true);
    if (anchor) addBadge(anchor, "点", "#64748b", 26, true);

    // 「站点」视角只框选充电站群，避免全程 bounds 把站点标记压缩到重叠
    const focusPts = canToggle && view === "stations" ? stationPts : pts;
    if (focusPts.length > 0) {
      // 仅当视角或点位集合变化时才调整视野，选中高亮不打断用户拖动/缩放
      const key =
        view +
        "|" +
        focusPts
          .map(([a, b]) => `${a.toFixed(5)},${b.toFixed(5)}`)
          .sort()
          .join(";");
      if (key !== boundsKeyRef.current) {
        boundsKeyRef.current = key;
        map.fitBounds(L.latLngBounds(focusPts), { padding: [36, 36], maxZoom: 17 });
      }
    }
  }, [origin, destination, anchor, stations, nearby, selected, view, canToggle]);

  return (
    <div className={cn("space-y-1", className)}>
      <div className="relative">
        {/* relative z-0 隔离 Leaflet 内部 z-index，避免盖住站内弹层 */}
        <div
          ref={divRef}
          className="relative z-0 h-[260px] w-full overflow-hidden rounded-[14px] border border-border/70"
        />
        {canToggle ? (
          <div className="absolute right-2 top-2 z-10 flex overflow-hidden rounded-full border border-border/70 bg-background/90 text-[11px] shadow-sm backdrop-blur">
            <ViewButton
              active={view === "stations"}
              text="站点"
              onClick={() => setView("stations")}
            />
            <ViewButton
              active={view === "all"}
              text="全程"
              onClick={() => setView("all")}
            />
          </div>
        ) : null}
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
        {origin ? <LegendDot color="#059669" text={`起：${origin.name}`} /> : null}
        {destination ? (
          <LegendDot color="#dc2626" text={`终：${destination.name}`} />
        ) : null}
        {anchor ? <LegendDot color="#64748b" text={`参考位置：${anchor.name}`} /> : null}
        <LegendDot color="#2563eb" text="数字＝推荐充电站（对应下方卡片编号）" />
        {nearby && nearby.length > 0 ? (
          <LegendDot color="#10b981" text="绿点＝周边其余充电站" />
        ) : null}
      </div>
    </div>
  );
}

function ViewButton({
  active,
  text,
  onClick,
}: {
  active: boolean;
  text: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "px-2.5 py-1 transition-colors",
        active
          ? "bg-primary text-primary-foreground"
          : "text-muted-foreground hover:text-foreground",
      )}
    >
      {text}
    </button>
  );
}

function LegendDot({ color, text }: { color: string; text: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      <span
        className="inline-block h-2.5 w-2.5 rounded-full border border-white/80 shadow-sm"
        style={{ backgroundColor: color }}
      />
      {text}
    </span>
  );
}
