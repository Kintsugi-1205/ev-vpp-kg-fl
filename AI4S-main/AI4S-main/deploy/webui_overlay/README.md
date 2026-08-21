# nanobot WebUI Overlay（AI4S 定制源码）

本目录是注入 **nanobot 官方 WebUI** 的 React/TS 源码补丁（非独立可构建工程）：
`src/` 下的组件在 nanobot webui 构建时被合并编译（无本地 `package.json`/`vite` 配置）。

## 组件

| 组件 | 作用 |
|---|---|
| `StationCards.tsx` | 渲染 ```` ```ev-stations ```` fenced JSON 为可点击充电站卡片；选站后触发行程闭环 |
| `StationMap.tsx` | Leaflet + 高德栅格瓦片（GCJ-02，免 JS Key）地图，标注起/终/站点 |
| `ArNavigator.tsx` | **真 AR 导航**：选站后取 `/api/ar/route` 真实路网 polyline → Leaflet 绘路线 + HUD；WebXR `immersive-ar`（Android Chrome/ARCore）启动相机 AR 叠加（DOM Overlay）；不支持时降级为地图+HUD |
| `MessageSpeakButton.tsx` / `useSpeechInput.ts` / `ev-bridge.ts` / `CarbonSettings.tsx` | 语音、WS 桥、设置等 |

## 选站 → AR 导航 → 碳核算闭环

1. nanobot skill 回 `ev-stations` 代码块 → `StationCards` 渲染卡片。
2. 用户点卡片 → `choose(station)` 发「我选择：站名」并置 `trip.phase = "ar_navigating"`。
3. `StationCards` 渲染 `<ArNavigator station origin onArrive={completeTrip}>`：
   - 取用户位置 → `GET ${CARBON_API_BASE}/api/ar/route`（carbon-api :8080）拿高德 driving 真实 polyline；
   - Leaflet 绘路线 + 起/终点；WebXR 可用则"启动 AR 实景导航"（DOM Overlay 于相机画面之上）；
   - 点"到达，结算碳积分" → `onArrive` → `completeTrip` → `POST /api/trip/complete`（碳核算→存证→积分）。

## 依赖

- **无新增 npm 依赖**：`ArNavigator` 复用现有 `leaflet` + `lucide-react`；WebXR 走浏览器原生 API（`navigator.xr` + `XRWebGLLayer`），不引入 `three`。
- 集成时确保 nanobot webui 的 tsconfig 包含本目录、且 `leaflet` 已在其 `package.json`。

## 运行前提

- **后端**：carbon-api（:8080）需暴露 `/api/ar/route`（见 `infrastructure/api/ar_api.py`）；设 `AMAP_API_KEY` 取真实路网，否则后端回退两点直线。
- **浏览器**：WebXR `immersive-ar` 需 **HTTPS 或 localhost** 授权相机——经 nanobot webui（localhost:8765）注入时满足；真 AR 实景仅在 Android Chrome（ARCore）可用，iOS Safari/桌面自动降级为地图+HUD。
- **TS 类型**：本目录无独立 `tsconfig`，未在仓库内做编译校验；WebXR 类型用本地最小垫片（`XRSessionHandle`/`XRSystemLike`），需在集成构建时随 nanobot webui 一起 `tsc` 验证。
