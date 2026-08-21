/**
 * 充电站选项卡片（AI4S overlay 新增，非 nanobot 官方文件）。
 *
 * 在聊天消息中渲染 ```ev-stations``` fenced JSON 为可点击卡片：
 * 协议支持对象 {origin?, destination?, anchor?, stations: [...]}
 * （卡片上方渲染 StationMap 地图标注出发地/目的地/各站位置），
 * 兼容旧版纯卡片数组（无坐标时不显示地图）。
 * 点击卡片 → 经 ev-bridge 现有 WS 通道发送「我选择：<站名>」，
 * 并自动启动路线导航（演示压缩进度条）；导航结束后自动调
 * POST /api/trip/complete 执行碳核算，并完成存证（Merkle 块账本）
 * 与碳积分入账，结果在卡片下方面板展示。
 * 语音选择走输入框麦克风（录音 → /api/stt 转写），不在卡片上重复。
 *
 * 带 code:string prop：MarkdownTextRenderer 的 pre 组件据此
 * （isRenderedCodeBlock）识别为已渲染代码块，不再套 <pre> 包裹。
 */

import { useCallback, useMemo, useState } from "react";
import { Check, Clock, Leaf, MapPin, ShieldCheck } from "lucide-react";

import { CARBON_API_BASE, sendEvMessage } from "@/lib/ev-bridge";
import { StationMap, type MapPoint, type StationMarker } from "@/components/StationMap";
import { ArNavigator } from "@/components/ArNavigator";
import { cn } from "@/lib/utils";

interface StationOption {
  name: string;
  distance_km?: number;
  carbon_points?: number;
  price?: string;
  /** 预计充电完成花费（如「充30kWh约34元」）。 */
  est_cost?: string;
  /** 预估补电量（kWh），结算时回传后端，避免按默认 30kWh 记账。 */
  est_kwh?: number;
  /** 站点坐标（GCJ-02），供地图标注；旧版协议无此字段。 */
  latitude?: number;
  longitude?: number;
  /** 绿电引导：未来 24h 内积分最高的开充整点（谷电），应急场景无此字段。 */
  best_hour?: number;
  /** 绿电引导：最佳时段开充预估碳积分。 */
  best_points?: number;
  /** 绿电引导：最佳时段名（如「谷电」）。 */
  best_period?: string;
  tags?: string[];
}

/** ev-stations 块解析结果：卡片 + 可选地图标注点。 */
interface StationsPayload {
  stations: StationOption[];
  origin?: MapPoint;
  destination?: MapPoint;
  anchor?: MapPoint;
  /** 周边其余充电站（非推荐），地图小绿点展示。 */
  nearby?: MapPoint[];
}

interface StationCardsProps {
  /** fenced 代码块原文（JSON 数组），供 pre 解包检测。 */
  code: string;
  className?: string;
}

/** 与 CarbonSettings 共用同一用户 ID（localStorage）。 */
function loadCarbonUser(): string {
  if (typeof window === "undefined") return "demo_user";
  return window.localStorage.getItem("ev_carbon_user") || "demo_user";
}

interface TripResult {
  accounting: {
    credit_id: string;
    grade: string;
    credited_kg: number;
    coal_saved_kg?: number;
    green_ratio: number;
  };
  anchor: { block_index: number; merkle_root: string };
  points: { issued: number; balance_after: number };
}

type TripPhase = "ar_navigating" | "accounting" | "done" | "error";

interface TripState {
  phase: TripPhase;
  station: StationOption;
  startedAt: string;
  result?: TripResult;
  error?: string;
}

function isMapPoint(v: unknown): v is MapPoint {
  if (!v || typeof v !== "object") return false;
  const p = v as Partial<MapPoint>;
  return (
    typeof p.name === "string" &&
    typeof p.latitude === "number" &&
    typeof p.longitude === "number"
  );
}

function parsePayload(code: string): StationsPayload | null {
  try {
    const parsed: unknown = JSON.parse(code);
    // 新协议：对象 {stations, origin?, destination?, anchor?, nearby?}；旧协议：纯数组
    const raw = Array.isArray(parsed)
      ? parsed
      : parsed && typeof parsed === "object"
        ? (parsed as { stations?: unknown }).stations
        : null;
    if (!Array.isArray(raw)) return null;
    const stations = raw.filter(
      (item): item is StationOption =>
        !!item && typeof item === "object" && typeof item.name === "string",
    );
    if (stations.length === 0) return null;
    const meta = Array.isArray(parsed)
      ? {}
      : (parsed as Record<string, unknown>);
    return {
      stations,
      origin: isMapPoint(meta.origin) ? meta.origin : undefined,
      destination: isMapPoint(meta.destination) ? meta.destination : undefined,
      anchor: isMapPoint(meta.anchor) ? meta.anchor : undefined,
      nearby: Array.isArray(meta.nearby)
        ? meta.nearby.filter(isMapPoint)
        : undefined,
    };
  } catch {
    return null;
  }
}

export function StationCards({ code, className }: StationCardsProps) {
  const payload = useMemo(() => parsePayload(code), [code]);
  const stations = payload?.stations ?? null;
  const [selected, setSelected] = useState<string | null>(null);
  const [trip, setTrip] = useState<TripState | null>(null);

  // 地图标记：带坐标的站点，标号与卡片序号（index+1）对齐
  const mapStations = useMemo<StationMarker[]>(
    () =>
      (stations ?? [])
        .map((st, i) => ({
          name: st.name,
          latitude: st.latitude,
          longitude: st.longitude,
          label: String(i + 1),
        }))
        .filter(
          (st): st is StationMarker =>
            typeof st.latitude === "number" && typeof st.longitude === "number",
        ),
    [stations],
  );
  const showMap =
    mapStations.length > 0 || !!payload?.origin || !!payload?.destination;

  // 导航结束 → 碳核算 + 存证 + 积分（后端一站式闭环）
  const completeTrip = useCallback(async (station: StationOption, startedAt: string) => {
    setTrip((prev) => (prev ? { ...prev, phase: "accounting" } : prev));
    try {
      const resp = await fetch(`${CARBON_API_BASE}/api/trip/complete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          user: loadCarbonUser(),
          station_name: station.name,
          distance_km: station.distance_km ?? 0,
          // 卡片预估补电量随行程动态变化，回传保证结算与卡片预估同口径
          ...(station.est_kwh ? { energy_kwh: station.est_kwh } : {}),
          started_at: startedAt,
          ended_at: new Date().toISOString(),
        }),
      });
      if (!resp.ok) throw new Error(`trip HTTP ${resp.status}`);
      const body = (await resp.json()) as {
        success: boolean;
        data?: TripResult;
        error_message?: string;
      };
      if (body.success && body.data) {
        setTrip((prev) =>
          prev ? { ...prev, phase: "done", result: body.data } : prev,
        );
      } else {
        setTrip((prev) =>
          prev
            ? { ...prev, phase: "error", error: body.error_message || "碳核算失败" }
            : prev,
        );
      }
    } catch {
      setTrip((prev) =>
        prev
          ? { ...prev, phase: "error", error: "无法连接碳积分 API（:8080），请确认服务已启动" }
          : prev,
      );
    }
  }, []);

  const choose = (station: StationOption) => {
    if (selected) return;
    if (sendEvMessage(`我选择：${station.name}`)) {
      setSelected(station.name);
      // 选站后进入真 AR 导航（替代旧的假进度条）；到达后由 completeTrip 结算
      setTrip({
        phase: "ar_navigating",
        station,
        startedAt: new Date().toISOString(),
      });
    }
  };

  // JSON 不合法时回退为普通代码块样式，不吞内容
  if (!stations) {
    return (
      <pre className="my-3 overflow-x-auto rounded-lg bg-muted/60 p-3 text-[12.5px]">
        <code>{code}</code>
      </pre>
    );
  }

  return (
    <div className={cn("my-3 space-y-2", className)}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[13px] font-medium text-muted-foreground">
          充电站选项（点击选择）
        </span>
      </div>
      {showMap ? (
        <StationMap
          origin={payload?.origin}
          destination={payload?.destination}
          anchor={payload?.anchor}
          stations={mapStations}
          nearby={payload?.nearby}
          selected={selected}
        />
      ) : null}
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {stations.map((station, index) => {
          const isSelected = selected === station.name;
          return (
            <button
              key={station.name}
              type="button"
              onClick={() => choose(station)}
              disabled={!!selected && !isSelected}
              className={cn(
                "flex flex-col gap-1.5 rounded-[14px] border p-3 text-left transition-all",
                isSelected
                  ? "border-emerald-500 bg-emerald-500/10"
                  : "border-border/70 bg-card hover:border-emerald-400/60 hover:shadow-md",
                !!selected && !isSelected && "opacity-50",
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[14px] font-semibold leading-tight">
                  {index + 1}. {station.name}
                </span>
                {isSelected ? <Check className="h-4 w-4 shrink-0 text-emerald-600" /> : null}
              </div>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted-foreground">
                {station.distance_km != null ? (
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="h-3 w-3" />
                    {station.distance_km} km
                  </span>
                ) : null}
                {station.carbon_points != null ? (
                  <span className="inline-flex items-center gap-1 text-emerald-600">
                    <Leaf className="h-3 w-3" />
                    +{station.carbon_points} 碳积分
                  </span>
                ) : null}
                {station.price ? <span>{station.price}</span> : null}
                {station.est_cost ? (
                  <span className="font-medium text-foreground/80">
                    {station.est_cost}
                  </span>
                ) : null}
              </div>
              {station.best_points != null && station.best_hour != null ? (
                <div className="inline-flex w-fit items-center gap-1 rounded-full bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-600">
                  <Clock className="h-3 w-3" />
                  等{String(station.best_hour).padStart(2, "0")}点
                  {station.best_period ?? "谷电"}充可得 +{station.best_points} 分
                </div>
              ) : null}
              {station.tags && station.tags.length > 0 ? (
                <div className="flex flex-wrap gap-1">
                  {station.tags.map((tag) => (
                    <span
                      key={tag}
                      className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground"
                    >
                      {tag}
                    </span>
                  ))}
                </div>
              ) : null}
            </button>
          );
        })}
      </div>
      {trip?.phase === "ar_navigating" ? (
        <ArNavigator
          station={trip.station}
          origin={
            payload?.origin
              ? { latitude: payload.origin.latitude, longitude: payload.origin.longitude }
              : undefined
          }
          onArrive={() => completeTrip(trip.station, trip.startedAt)}
        />
      ) : trip ? (
        <TripPanel trip={trip} />
      ) : null}
    </div>
  );
}

/** 导航与碳核算闭环状态面板（选站后展示在卡片下方）。 */
function TripPanel({ trip }: { trip: TripState }) {
  if (trip.phase === "accounting") {
    return (
      <div className="animate-pulse rounded-[14px] border border-border/70 bg-muted/40 p-3 text-[13px] text-muted-foreground">
        已到达 {trip.station.name}，正在碳核算并存证…
      </div>
    );
  }

  if (trip.phase === "error") {
    return (
      <div className="rounded-[14px] border border-red-400/50 bg-red-500/5 p-3 text-[13px] text-red-600 dark:text-red-400">
        碳核算未完成：{trip.error}
      </div>
    );
  }

  const { accounting, anchor, points } = trip.result!;
  return (
    <div className="space-y-1.5 rounded-[14px] border border-emerald-500/50 bg-emerald-500/5 p-3 text-[13px]">
      <div className="flex items-center gap-2 font-medium text-emerald-700 dark:text-emerald-400">
        <ShieldCheck className="h-4 w-4" />
        行程完成：碳核算 · 存证 · 积分已入账
      </div>
      <div className="grid gap-x-4 gap-y-1 text-[12.5px] text-muted-foreground sm:grid-cols-2">
        <span>
          碳核算：<b className="text-foreground">{accounting.grade} 级</b> · 减排{" "}
          {accounting.credited_kg.toFixed(2)} kg · 绿电 {Math.round(accounting.green_ratio * 100)}%
        </span>
        <span>
          存证：块 #{anchor.block_index} · root {anchor.merkle_root.slice(0, 12)}…
        </span>
        <span className="text-emerald-600">
          碳积分 +{points.issued}（余额 {points.balance_after}）
        </span>
        <span>凭证：{accounting.credit_id.slice(0, 19)}…</span>
      </div>
      {accounting.coal_saved_kg != null && accounting.coal_saved_kg > 0 && (
        <div className="text-[12px] text-muted-foreground/80">
          相当于替代煤电减排 {accounting.coal_saved_kg.toFixed(2)} kg CO₂（仅供参考，不计积分）
        </div>
      )}
    </div>
  );
}
