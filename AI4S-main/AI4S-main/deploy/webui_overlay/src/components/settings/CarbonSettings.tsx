/**
 * 碳积分设置分区（AI4S overlay 新增，非 nanobot 官方文件）。
 *
 * 注册为 SettingsView 的 "carbon" 分区：
 * - 用户 ID 输入（localStorage 持久化，默认 demo_user）；
 * - fetch carbon API（:8080）summary/records 展示余额、等级、
 *   累计减排与最近充电积分记录明细；
 * - API 不在线时显示降级提示，不阻塞其它设置页。
 */

import { useCallback, useEffect, useState } from "react";
import { Leaf, RefreshCw } from "lucide-react";

import { CARBON_API_BASE } from "@/lib/ev-bridge";
import { cn } from "@/lib/utils";

const USER_STORAGE_KEY = "ev_carbon_user";
const DEFAULT_USER = "demo_user";

interface CarbonSummary {
  user: string;
  balance: number;
  total_earned: number;
  total_redeemed: number;
  txn_count: number;
  estimated_co2_kg: number;
}

interface CarbonRecord {
  txn_id: string;
  delta: number;
  kind: string;
  source: string;
  ref: string;
  issued_at: string;
}

/** 依累计获得积分划分等级（与演示口径一致）。 */
function levelOf(totalEarned: number): { level: string; hint: string } {
  if (totalEarned >= 1000) return { level: "A", hint: "绿色出行先锋" };
  if (totalEarned >= 300) return { level: "B", hint: "低碳出行达人" };
  return { level: "C", hint: "低碳出行新人" };
}

function loadStoredUser(): string {
  if (typeof window === "undefined") return DEFAULT_USER;
  return window.localStorage.getItem(USER_STORAGE_KEY) || DEFAULT_USER;
}

export function CarbonSettings() {
  const [userInput, setUserInput] = useState(loadStoredUser);
  const [activeUser, setActiveUser] = useState(loadStoredUser);
  const [summary, setSummary] = useState<CarbonSummary | null>(null);
  const [records, setRecords] = useState<CarbonRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [offline, setOffline] = useState(false);

  const refresh = useCallback(async (user: string) => {
    setLoading(true);
    setOffline(false);
    try {
      const [summaryResp, recordsResp] = await Promise.all([
        fetch(`${CARBON_API_BASE}/api/carbon/summary?user=${encodeURIComponent(user)}`),
        fetch(`${CARBON_API_BASE}/api/carbon/records?user=${encodeURIComponent(user)}&limit=20`),
      ]);
      const summaryBody = await summaryResp.json();
      const recordsBody = await recordsResp.json();
      if (!summaryBody.success || !recordsBody.success) throw new Error("carbon api error");
      setSummary(summaryBody.data as CarbonSummary);
      setRecords((recordsBody.data.records ?? []) as CarbonRecord[]);
    } catch {
      setOffline(true);
      setSummary(null);
      setRecords([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh(activeUser);
  }, [activeUser, refresh]);

  const applyUser = () => {
    const user = userInput.trim() || DEFAULT_USER;
    window.localStorage.setItem(USER_STORAGE_KEY, user);
    setUserInput(user);
    setActiveUser(user);
  };

  const level = summary ? levelOf(summary.total_earned) : null;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Leaf className="h-5 w-5 text-emerald-600" />
        <h2 className="text-[16px] font-semibold">碳积分</h2>
      </div>

      {/* 用户 ID */}
      <div className="flex flex-wrap items-center gap-2">
        <label className="text-[13px] text-muted-foreground" htmlFor="carbon-user-input">
          用户 ID
        </label>
        <input
          id="carbon-user-input"
          value={userInput}
          onChange={(e) => setUserInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") applyUser();
          }}
          className="h-9 rounded-[10px] border border-border/70 bg-background px-3 text-[13px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
        <button
          type="button"
          onClick={applyUser}
          className="h-9 rounded-[10px] border border-border/70 px-3 text-[13px] transition-colors hover:bg-muted/55"
        >
          查询
        </button>
        <button
          type="button"
          onClick={() => void refresh(activeUser)}
          aria-label="刷新"
          className="inline-flex h-9 w-9 items-center justify-center rounded-[10px] border border-border/70 transition-colors hover:bg-muted/55"
        >
          <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
        </button>
      </div>

      {offline ? (
        <div className="rounded-[14px] border border-amber-400/40 bg-amber-500/10 px-4 py-3 text-[13px] text-amber-700 dark:text-amber-400">
          碳积分 API（{CARBON_API_BASE}）暂不可用。请先启动服务：
          <code className="ml-1 rounded bg-muted px-1.5 py-0.5 text-[12px]">
            python scripts/carbon_api_server.py
          </code>
        </div>
      ) : null}

      {/* 概览统计卡 */}
      {summary ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard label="当前余额" value={`${summary.balance} 分`} accent />
          <StatCard
            label="碳信用等级"
            value={level ? `${level.level} 级` : "—"}
            hint={level?.hint}
          />
          <StatCard
            label="累计减排"
            value={`${summary.estimated_co2_kg.toFixed(1)} kg CO₂`}
            hint={`累计获得 ${summary.total_earned} 分`}
          />
          <StatCard
            label="交易笔数"
            value={`${summary.txn_count} 笔`}
            hint={`已兑换 ${summary.total_redeemed} 分`}
          />
        </div>
      ) : null}

      {/* 充电积分记录明细 */}
      {summary ? (
        <div className="space-y-2">
          <h3 className="text-[14px] font-medium">最近充电积分记录</h3>
          {records.length === 0 ? (
            <p className="text-[13px] text-muted-foreground">
              暂无积分记录。完成一次充电后即可获得碳积分。
            </p>
          ) : (
            <div className="overflow-x-auto rounded-[14px] border border-border/70">
              <table className="w-full text-[13px]">
                <thead>
                  <tr className="border-b border-border/70 bg-muted/40 text-left text-muted-foreground">
                    <th className="px-3 py-2 font-medium">时间</th>
                    <th className="px-3 py-2 font-medium">类型</th>
                    <th className="px-3 py-2 font-medium">来源</th>
                    <th className="px-3 py-2 font-medium">关联单据</th>
                    <th className="px-3 py-2 text-right font-medium">积分变动</th>
                  </tr>
                </thead>
                <tbody>
                  {records.map((record) => (
                    <tr key={record.txn_id} className="border-b border-border/40 last:border-b-0">
                      <td className="px-3 py-2 tabular-nums text-muted-foreground">
                        {record.issued_at?.slice(0, 19).replace("T", " ")}
                      </td>
                      <td className="px-3 py-2">
                        {record.kind === "issue" ? "发放" : record.kind === "redeem" ? "兑换" : record.kind}
                      </td>
                      <td className="px-3 py-2">{record.source}</td>
                      <td className="px-3 py-2 text-muted-foreground">{record.ref || "—"}</td>
                      <td
                        className={cn(
                          "px-3 py-2 text-right font-medium tabular-nums",
                          record.delta >= 0 ? "text-emerald-600" : "text-red-500",
                        )}
                      >
                        {record.delta >= 0 ? `+${record.delta}` : record.delta}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}

function StatCard({
  label,
  value,
  hint,
  accent,
}: {
  label: string;
  value: string;
  hint?: string;
  accent?: boolean;
}) {
  return (
    <div
      className={cn(
        "rounded-[14px] border p-4",
        accent ? "border-emerald-500/40 bg-emerald-500/5" : "border-border/70 bg-card",
      )}
    >
      <div className="text-[12px] text-muted-foreground">{label}</div>
      <div className={cn("mt-1 text-[20px] font-semibold", accent && "text-emerald-600")}>
        {value}
      </div>
      {hint ? <div className="mt-0.5 text-[11px] text-muted-foreground/80">{hint}</div> : null}
    </div>
  );
}
