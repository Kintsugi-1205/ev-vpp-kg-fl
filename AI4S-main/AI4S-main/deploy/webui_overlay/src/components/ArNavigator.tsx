/**
 * AR 导航组件（AI4S overlay 新增，非 nanobot 官方文件）。
 *
 * 在 StationCards 用户**选中充电站后**渲染，替代旧的 6 秒假进度条：
 * 1. 取用户位置（origin 或 navigator.geolocation）→ GET /api/ar/route 取
 *    高德 driving **真实路网 polyline**（无 AMAP_API_KEY 时后端回退两点直线）；
 * 2. Leaflet + 高德栅格瓦片（免 JS Key，与 StationMap 同系）绘制路线 + 起/终；
 * 3. 设备支持 WebXR immersive-ar（Android Chrome/ARCore）时，"启动 AR 实景导航"
 *    以 DOM Overlay 模式起 AR 会话——相机画面 + 站点标签浮层；
 * 4. 不支持 WebXR（iOS/桌面）→ 仅地图+HUD 降级（仍是真实路网）；
 * 5. "到达" → onArrive（由 StationCards 调 /api/trip/complete 走碳核算闭环）。
 *
 * 注：WebXR 会话需要 HTTPS 或 localhost 授权相机；overlay 经 nanobot webui
 * (localhost:8765) 注入时满足。WebXR 细节需在 Android Chrome 真机验证。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Navigation, Crosshair, CheckCircle2, Clock } from "lucide-react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

import { CARBON_API_BASE } from "@/lib/ev-bridge";
import { cn } from "@/lib/utils";

/** 高德栅格瓦片（GCJ-02，与站点坐标同系，免 JS Key）——与 StationMap 一致。 */
const AMAP_TILE_URL =
  "https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}";

/** 纯 CSS 圆点图标（避免 Leaflet 默认 marker 图片在打包后失效成裂图）。 */
function badgeIcon(label: string, bg: string): L.DivIcon {
  return L.divIcon({
    className: "",
    html:
      `<div style="width:24px;height:24px;border-radius:9999px;background:${bg};color:#fff;` +
      `display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:600;` +
      `border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.4)">${label}</div>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
  });
}

/** 默认起点：华东理工大学徐汇校区（梅陇路 130 号）。无 origin 且定位不可用/失败时用。 */
const DEFAULT_ORIGIN: [number, number] = [31.145, 121.447];

interface StationLike {
  name: string;
  latitude?: number;
  longitude?: number;
}

interface ArRouteData {
  polyline: [number, number][];
  distance_km: number;
  duration_min: number;
  steps: string[];
  route_source: string;
  ar_payload: {
    target_station?: { name?: string; cost_cny?: number; carbon_kg?: number; grade?: string };
    save_cny?: number;
    save_co2_kg?: number;
    hud?: { primary?: string; secondary?: string; detail?: string };
  };
}

interface ArNavigatorProps {
  station: StationLike;
  origin?: { latitude: number; longitude: number };
  onArrive: () => void;
  className?: string;
}

interface ArState {
  loading: boolean;
  error?: string;
  data?: ArRouteData;
  user?: [number, number];
  arSupported: boolean;
  arActive: boolean;
}

// ── WebXR 最小类型垫片（stock DOM lib 缺完整 WebXR 类型）──
interface XRSessionHandle {
  updateRenderState(state: { baseLayer: unknown }): void;
  requestReferenceSpace(type: string): Promise<unknown>;
  requestAnimationFrame(cb: () => void): number;
  addEventListener(type: "end", cb: () => void): void;
  end(): Promise<void>;
}
interface XRSystemLike {
  isSessionSupported(mode: string): Promise<boolean>;
  requestSession(mode: string, opts: Record<string, unknown>): Promise<XRSessionHandle>;
}
type XRGlobal = typeof globalThis & {
  XRWebGLLayer?: new (s: XRSessionHandle, gl: WebGLRenderingContext) => { framebuffer: WebGLFramebuffer | null };
};

function getNavigatorXr(): XRSystemLike | undefined {
  return (navigator as unknown as { xr?: XRSystemLike }).xr;
}

function getErrorMessage(e: unknown): string {
  return e instanceof Error ? e.message : "未知错误";
}

export function ArNavigator({ station, origin, onArrive, className }: ArNavigatorProps) {
  const [state, setState] = useState<ArState>({
    loading: true,
    arSupported: false,
    arActive: false,
  });
  const mapRef = useRef<HTMLDivElement | null>(null);
  const mapInstance = useRef<L.Map | null>(null);
  const arOverlayRef = useRef<HTMLDivElement | null>(null);
  const sessionRef = useRef<XRSessionHandle | null>(null);

  // 1. 定位 + 取真实路线
  useEffect(() => {
    let cancelled = false;

    const fetchRoute = (lat: number, lng: number) => {
      if (station.latitude == null || station.longitude == null) {
        setState((s) => ({ ...s, loading: false, error: "缺少站点坐标，无法规划路线" }));
        return;
      }
      const url = new URL(`${CARBON_API_BASE}/api/ar/route`);
      url.searchParams.set("user_lat", String(lat));
      url.searchParams.set("user_lng", String(lng));
      url.searchParams.set("station_lat", String(station.latitude));
      url.searchParams.set("station_lng", String(station.longitude));
      url.searchParams.set("station_name", station.name);
      fetch(url.toString())
        .then((r) => r.json())
        .then((body: { success: boolean; data?: ArRouteData; error_message?: string }) => {
          if (cancelled) return;
          if (body.success && body.data) {
            setState((s) => ({ ...s, loading: false, data: body.data, user: [lat, lng] }));
          } else {
            setState((s) => ({ ...s, loading: false, error: body.error_message || "路线获取失败" }));
          }
        })
        .catch((e: unknown) => {
          if (!cancelled) setState((s) => ({ ...s, loading: false, error: getErrorMessage(e) }));
        });
    };

    if (origin) {
      fetchRoute(origin.latitude, origin.longitude);
    } else if (typeof navigator !== "undefined" && navigator.geolocation) {
      navigator.geolocation.getCurrentPosition(
        (pos) => fetchRoute(pos.coords.latitude, pos.coords.longitude),
        () => fetchRoute(DEFAULT_ORIGIN[0], DEFAULT_ORIGIN[1]),
        { enableHighAccuracy: true, timeout: 8000 },
      );
    } else {
      fetchRoute(DEFAULT_ORIGIN[0], DEFAULT_ORIGIN[1]);
    }

    // WebXR 能力探测（异常静默 → 视为不支持）
    getNavigatorXr()?.isSessionSupported("immersive-ar")
      .then((ok: boolean) => { if (!cancelled) setState((s) => ({ ...s, arSupported: ok })); })
      .catch(() => {});

    return () => { cancelled = true; };
  }, [station, origin]);

  // 2. Leaflet 地图 + 真实路线 polyline
  useEffect(() => {
    if (!state.data || !state.user || !mapRef.current) return;
    if (mapInstance.current) { mapInstance.current.remove(); mapInstance.current = null; }
    const map = L.map(mapRef.current, { center: state.user, zoom: 14 });
    L.tileLayer(AMAP_TILE_URL, { subdomains: ["0", "1", "2", "3", "4"], maxZoom: 19 }).addTo(map);
    const stationPt: [number, number] = [station.latitude!, station.longitude!];
    const pts: [number, number][] = state.data.polyline.length >= 2
      ? state.data.polyline
      : [state.user, stationPt];
    L.polyline(pts, { color: "#16a34a", weight: 5, opacity: 0.85 }).addTo(map);
    L.marker(state.user, { icon: badgeIcon("我", "#2563eb") }).addTo(map).bindTooltip("我的位置");
    L.marker(stationPt, { icon: badgeIcon("充", "#16a34a") }).addTo(map).bindTooltip(station.name);
    map.fitBounds(L.latLngBounds(pts).pad(0.2));
    mapInstance.current = map;
    return () => { mapInstance.current?.remove(); mapInstance.current = null; };
  }, [state.data, state.user, station]);

  // 卸载时结束 AR 会话
  useEffect(() => () => { void sessionRef.current?.end(); }, []);

  // 3. 启动 WebXR AR（DOM Overlay：相机画面 + React 渲染的站点标签浮层）
  const startAr = useCallback(async () => {
    const xr = getNavigatorXr();
    const XRLayer = (globalThis as XRGlobal).XRWebGLLayer;
    if (!xr || !arOverlayRef.current || !XRLayer) return;
    try {
      const session = await xr.requestSession("immersive-ar", {
        optionalFeatures: ["dom-overlay", "hit-test"],
        domOverlay: { root: arOverlayRef.current },
      });
      const canvas = document.createElement("canvas");
      const gl = canvas.getContext("webgl", { xrCompatible: true }) as WebGLRenderingContext | null;
      if (!gl) throw new Error("WebGL 不可用");
      const layer = new XRLayer(session, gl);
      session.updateRenderState({ baseLayer: layer });
      await session.requestReferenceSpace("local");
      let stopped = false;
      const loop = () => {
        if (stopped) return;
        session.requestAnimationFrame(() => {
          gl.bindFramebuffer(gl.FRAMEBUFFER, layer.framebuffer);
          gl.clearColor(0, 0, 0, 0);
          gl.clear(gl.COLOR_BUFFER_BIT);
          loop();
        });
      };
      session.addEventListener("end", () => {
        stopped = true;
        sessionRef.current = null;
        setState((s) => ({ ...s, arActive: false }));
      });
      sessionRef.current = session;
      loop();
      setState((s) => ({ ...s, arActive: true }));
    } catch (e: unknown) {
      setState((s) => ({ ...s, error: getErrorMessage(e) }));
    }
  }, []);

  const endAr = useCallback(() => { void sessionRef.current?.end(); }, []);

  const hud = state.data?.ar_payload.hud;
  const target = state.data?.ar_payload.target_station;

  return (
    <div className={cn("my-2 space-y-2 rounded-[14px] border border-emerald-400/40 bg-card p-3", className)}>
      <div className="flex items-center gap-2 text-[13px] font-medium text-emerald-700 dark:text-emerald-400">
        <Navigation className="h-4 w-4" />
        {hud?.primary ?? `导航至 ${station.name}`}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-muted-foreground">
        {state.data ? (
          <>
            <span>距离 {state.data.distance_km} km · 预计 {state.data.duration_min} 分钟</span>
            {target?.cost_cny != null ? <span>费用 ¥{target.cost_cny.toFixed(1)}</span> : null}
            {target?.grade ? <span className="text-emerald-600">{target.grade} 级碳信用</span> : null}
            <span>{state.data.route_source === "amap" ? "真实路网" : "直线估算（未配 AMAP_API_KEY）"}</span>
          </>
        ) : null}
      </div>

      {state.loading ? <div className="text-[12px] text-muted-foreground">规划路线中…</div> : null}
      {state.error ? <div className="text-[12px] text-red-600">{state.error}</div> : null}

      <div ref={mapRef} className="h-[260px] w-full overflow-hidden rounded-lg" />

      {/* AR 叠加层：WebXR 会话激活时作为 domOverlay root（相机画面在底层） */}
      <div ref={arOverlayRef} className={cn("relative", !state.arActive && "hidden")}>
        <div className="pointer-events-none absolute left-1/2 top-6 -translate-x-1/2 rounded-full bg-black/55 px-3 py-1 text-[13px] text-white">
          🎯 {station.name} · {state.data?.distance_km ?? "?"} km
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {state.arSupported && !state.arActive ? (
          <button type="button" onClick={startAr}
            className="inline-flex items-center gap-1 rounded-full bg-emerald-600 px-3 py-1.5 text-[12px] font-medium text-white hover:bg-emerald-700">
            <Crosshair className="h-3.5 w-3.5" /> 启动 AR 实景导航
          </button>
        ) : null}
        {state.arActive ? (
          <button type="button" onClick={endAr}
            className="inline-flex items-center gap-1 rounded-full border border-border px-3 py-1.5 text-[12px] hover:bg-muted">
            结束 AR
          </button>
        ) : null}
        {!state.arSupported ? (
          <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
            <Clock className="h-3 w-3" /> 此设备不支持 WebXR AR，使用上方地图导航
          </span>
        ) : null}
        <button type="button" onClick={onArrive}
          className="inline-flex items-center gap-1 rounded-full border border-emerald-500 px-3 py-1.5 text-[12px] font-medium text-emerald-700 hover:bg-emerald-500/10">
          <CheckCircle2 className="h-3.5 w-3.5" /> 到达，结算碳积分
        </button>
      </div>
    </div>
  );
}
