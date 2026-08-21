#!/usr/bin/env python3
"""对 nanobot v0.3.0 webui 源码应用 AI4S EV 定制的 25 处最小编辑。

用法：
    python3 deploy/webui_patches/apply_source_edits.py <nanobot-src 路径>

幂等：已应用过（找不到原文或已含新文）时跳过该处并提示。
编辑完成后可用 git diff 生成 .patch 存档：
    cd <nanobot-src> && git diff webui/src > <AI4S>/deploy/webui_patches/ev-customizations.patch
"""

from __future__ import annotations

import sys
from pathlib import Path

EDITS: list[tuple[str, str, str, str]] = [
    # (相对路径, 说明, 原文, 新文)
    (
        "webui/package.json",
        "新增 leaflet 依赖（StationMap 地图可视化）",
        '    "lucide-react": "^0.469.0",',
        '    "leaflet": "^1.9.4",\n    "lucide-react": "^0.469.0",',
    ),
    (
        "webui/package.json",
        "新增 @types/leaflet 开发依赖（StationMap 类型）",
        '    "@types/node": "^24.0.0",',
        '    "@types/leaflet": "^1.9.12",\n    "@types/node": "^24.0.0",',
    ),
    (
        "webui/src/components/Sidebar.tsx",
        "删除 CalendarClock import（noUnusedLocals）",
        "import {\n  Archive,\n  Brain,\n  CalendarClock,\n  Menu,",
        "import {\n  Archive,\n  Brain,\n  Menu,",
    ),
    (
        "webui/src/components/Sidebar.tsx",
        "删除侧边栏 Automations 按钮",
        """        <SidebarActionButton
          collapsed={collapsed}
          label={t("sidebar.automations", { defaultValue: "Automations" })}
          onClick={props.onOpenAutomations}
          onIntent={props.onSettingsIntent}
          active={props.activeUtility === "automations"}
          icon={<CalendarClock className="h-4 w-4" />}
        />
        {props.archivedCount ? (""",
        "        {props.archivedCount ? (",
    ),
    (
        "webui/src/components/Sidebar.tsx",
        "lucide 导入 Leaf 图标（锚在 Menu/Search 之间，避开上一条编辑的幂等标记文本）",
        "  Menu,\n  Search,",
        "  Menu,\n  Leaf,\n  Search,",
    ),
    (
        "webui/src/components/Sidebar.tsx",
        "SidebarProps 加 onOpenCarbon / carbonActive",
        "  onOpenAutomations: () => void;\n"
        "  onSettingsIntent?: () => void;\n"
        "  onOpenSearch: () => void;\n"
        '  activeUtility?: "apps" | "skills" | "automations" | null;',
        "  onOpenAutomations: () => void;\n"
        "  onOpenCarbon: () => void;\n"
        "  onSettingsIntent?: () => void;\n"
        "  onOpenSearch: () => void;\n"
        '  activeUtility?: "apps" | "skills" | "automations" | null;\n'
        "  carbonActive?: boolean;",
    ),
    (
        "webui/src/components/Sidebar.tsx",
        "Skills 按钮后插入碳积分入口（依赖上方 Automations 按钮删除后的锚点）",
        '          icon={<Brain className="h-4 w-4" />}\n'
        "        />\n"
        "        {props.archivedCount ? (",
        '          icon={<Brain className="h-4 w-4" />}\n'
        "        />\n"
        "        <SidebarActionButton\n"
        "          collapsed={collapsed}\n"
        '          label={t("sidebar.carbon", { defaultValue: "碳积分" })}\n'
        "          onClick={props.onOpenCarbon}\n"
        "          onIntent={props.onSettingsIntent}\n"
        "          active={props.carbonActive === true}\n"
        '          icon={<Leaf className="h-4 w-4" />}\n'
        "        />\n"
        "        {props.archivedCount ? (",
    ),
    (
        "webui/src/App.tsx",
        "SETTINGS_SECTION_KEYS 注册 carbon（深链 #/settings?section=carbon 生效）",
        '  "runtime",\n  "advanced",\n];',
        '  "runtime",\n  "advanced",\n  "carbon",\n];',
    ),
    (
        "webui/src/App.tsx",
        "新增 onOpenCarbon 回调（侧边栏碳积分入口 → Settings carbon 分区）",
        "  const onSettingsIntent = useCallback(() => {\n"
        "    void loadSettingsView();\n"
        "  }, []);",
        "  const onOpenCarbon = useCallback(() => {\n"
        '    onOpenSettings("carbon");\n'
        "  }, [onOpenSettings]);\n\n"
        "  const onSettingsIntent = useCallback(() => {\n"
        "    void loadSettingsView();\n"
        "  }, []);",
    ),
    (
        "webui/src/App.tsx",
        "sidebarProps 接线 onOpenCarbon / carbonActive",
        "    onOpenSkills,\n"
        "    onSettingsIntent,\n"
        "    onOpenSearch: onOpenSessionSearch,\n"
        '    activeUtility: view === "apps" || view === "automations" || view === "skills" ? view : null,',
        "    onOpenSkills,\n"
        "    onOpenCarbon,\n"
        "    onSettingsIntent,\n"
        "    onOpenSearch: onOpenSessionSearch,\n"
        '    activeUtility: view === "apps" || view === "automations" || view === "skills" ? view : null,\n'
        '    carbonActive: view === "settings" && settingsInitialSection === "carbon",',
    ),
    (
        "webui/src/components/settings/SettingsView.tsx",
        "导入 CarbonSettings 组件",
        'import { SkillsCatalogSettings } from "@/components/settings/SkillsCatalogSettings";',
        'import { CarbonSettings } from "@/components/settings/CarbonSettings";\n'
        'import { SkillsCatalogSettings } from "@/components/settings/SkillsCatalogSettings";',
    ),
    (
        "webui/src/components/settings/SettingsView.tsx",
        "SettingsSectionKey 加 carbon",
        '  | "runtime"\n  | "advanced";',
        '  | "runtime"\n  | "advanced"\n  | "carbon";',
    ),
    (
        "webui/src/components/settings/SettingsView.tsx",
        "renderSection 加 carbon 分支",
        "      default:\n        return null;\n    }\n  };",
        '      case "carbon":\n        return <CarbonSettings />;\n'
        "      default:\n        return null;\n    }\n  };",
    ),
    (
        "webui/src/components/MarkdownTextRenderer.tsx",
        "导入 StationCards",
        'import { CodeBlock } from "@/components/CodeBlock";',
        'import { CodeBlock } from "@/components/CodeBlock";\n'
        'import { StationCards } from "@/components/StationCards";',
    ),
    (
        "webui/src/components/MarkdownTextRenderer.tsx",
        "code 渲染器拦截 ev-stations fenced 块",
        "      code({ className: cls, children: kids, node: _node, ...props }) {\n"
        "        void _node;\n"
        '        const match = /language-(\\w+)/.exec(cls || "");',
        "      code({ className: cls, children: kids, node: _node, ...props }) {\n"
        "        void _node;\n"
        "        /* EV 定制：```ev-stations``` fenced JSON → 充电站选项卡片 */\n"
        '        if ((cls || "").includes("language-ev-stations")) {\n'
        '          return <StationCards code={String(kids).replace(/\\n$/, "")} />;\n'
        "        }\n"
        '        const match = /language-(\\w+)/.exec(cls || "");',
    ),
    (
        "webui/src/components/MarkdownTextRenderer.tsx",
        "pre 渲染器拦截 ev-stations fenced 块（fenced 块由 pre 先接管，code override 不会执行）",
        "        const fence = codeFenceFromPreChild(lone);\n"
        "        if (fence) {\n",
        "        const fence = codeFenceFromPreChild(lone);\n"
        "        /* EV 定制：```ev-stations``` fenced JSON → 充电站选项卡片 */\n"
        '        if (fence && fence.language === "ev-stations") {\n'
        "          return <StationCards code={fence.code} />;\n"
        "        }\n"
        "        if (fence) {\n",
    ),
    (
        "webui/src/components/MessageBubble.tsx",
        "导入 MessageSpeakButton",
        'import { MarkdownText } from "@/components/MarkdownText";',
        'import { MarkdownText } from "@/components/MarkdownText";\n'
        'import { MessageSpeakButton } from "@/components/MessageSpeakButton";',
    ),
    (
        "webui/src/components/MessageBubble.tsx",
        "footer 行显示条件加朗读按钮",
        "  const showAssistantFooterRow = showCopyButton || showForkButton || showLatencyFooter;",
        "  const showAssistantFooterRow =\n"
        "    showCopyButton || showForkButton || showLatencyFooter || showAssistantActions;",
    ),
    (
        "webui/src/components/MessageBubble.tsx",
        "复制按钮旁加朗读按钮",
        "                {showCopyButton ? (\n"
        "                  <MessageCopyButton content={message.content} />\n"
        "                ) : null}",
        "                {showCopyButton ? (\n"
        "                  <MessageCopyButton content={message.content} />\n"
        "                ) : null}\n"
        "                {showAssistantActions ? (\n"
        "                  <MessageSpeakButton content={message.content} />\n"
        "                ) : null}",
    ),
    (
        "webui/src/components/thread/ThreadShell.tsx",
        "导入 registerEvSender",
        "import {\n"
        "  MCP_PRESETS_CHANGED_EVENT,\n"
        "  installedMcpPresetsFromPayload,\n"
        "  isMcpPresetsPayload,\n"
        '} from "@/lib/mcp-preset-events";',
        "import {\n"
        "  MCP_PRESETS_CHANGED_EVENT,\n"
        "  installedMcpPresetsFromPayload,\n"
        "  isMcpPresetsPayload,\n"
        '} from "@/lib/mcp-preset-events";\n'
        'import { registerEvSender } from "@/lib/ev-bridge";',
    ),
    (
        "webui/src/components/thread/ThreadShell.tsx",
        "注册 ev-bridge 发送通道",
        "  const handleOpenFilePreview = useCallback((path: string) => {",
        "  // EV 定制：注册 StationCards 卡片点击 → 现有聊天发送通道\n"
        "  useEffect(\n"
        "    () => registerEvSender((content) => handleThreadSend(content)),\n"
        "    [handleThreadSend],\n"
        "  );\n\n"
        "  const handleOpenFilePreview = useCallback((path: string) => {",
    ),
    (
        "webui/src/components/thread/ThreadComposer.tsx",
        "lucide 导入 AudioLines 图标",
        "  Activity,\n  ArrowUp,",
        "  Activity,\n  ArrowUp,\n  AudioLines,",
    ),
    (
        "webui/src/components/thread/ThreadComposer.tsx",
        "导入 useSpeechInput",
        'import { Button } from "@/components/ui/button";',
        'import { Button } from "@/components/ui/button";\n'
        'import { useSpeechInput } from "@/hooks/useSpeechInput";',
    ),
    (
        "webui/src/components/thread/ThreadComposer.tsx",
        "接入语音输入 hook（录音 → /api/stt 本地 whisper 转写）",
        "  const clearVoiceErrorTimers = useCallback(() => {",
        "  // EV 定制：语音输入（录音 → 碳积分 API /api/stt 本地 whisper 转写），\n"
        "  // 转写文本追加进输入框，失败提示复用 inlineError 横幅\n"
        "  const speechInput = useSpeechInput(appendTranscription, setInlineError);\n\n"
        "  const clearVoiceErrorTimers = useCallback(() => {",
    ),
    (
        "webui/src/components/thread/ThreadComposer.tsx",
        "语音按钮旁加录音转写麦克风",
        "            {showVoiceButton ? (\n"
        "              <TooltipProvider delayDuration={220} skipDelayDuration={80}>",
        "            {speechInput.supported ? (\n"
        "              <Button\n"
        '                type="button"\n'
        '                size="icon"\n'
        '                variant="ghost"\n'
        "                disabled={speechInput.transcribing}\n"
        "                aria-label={\n"
        "                  speechInput.listening\n"
        '                    ? "停止录音并转写"\n'
        "                    : speechInput.transcribing\n"
        '                      ? "转写中…"\n'
        '                      : "语音输入"\n'
        "                }\n"
        "                title={\n"
        "                  speechInput.listening\n"
        '                    ? "停止录音并转写"\n'
        "                    : speechInput.transcribing\n"
        '                      ? "转写中…"\n'
        '                      : "语音输入"\n'
        "                }\n"
        "                onClick={speechInput.listening ? speechInput.stop : speechInput.start}\n"
        "                className={cn(\n"
        '                  "thread-composer-action touch-target rounded-full border border-transparent text-muted-foreground hover:bg-muted/65 hover:text-foreground",\n'
        '                  isHero ? "h-8 w-8" : "h-9 w-9",\n'
        "                  speechInput.listening &&\n"
        '                    "bg-red-500 text-white shadow-[0_8px_20px_rgba(239,68,68,0.22)] hover:bg-red-500 hover:text-white",\n'
        '                  speechInput.transcribing && "animate-pulse",\n'
        "                )}\n"
        "              >\n"
        '                <AudioLines className="h-4 w-4" />\n'
        "              </Button>\n"
        "            ) : null}\n"
        "            {showVoiceButton ? (\n"
        "              <TooltipProvider delayDuration={220} skipDelayDuration={80}>",
    ),
]


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1]).expanduser().resolve()
    if not (root / "webui/src").is_dir():
        print(f"error: {root} 不是 nanobot 源码目录（缺 webui/src）")
        return 2

    applied = skipped = failed = 0
    for rel, desc, old, new in EDITS:
        path = root / rel
        text = path.read_text(encoding="utf-8")
        # 幂等：插入式编辑（old ⊂ new）先查 new，避免重跑时重复插入；
        # 删除/替换式编辑先查 old（new 可能本就存在于原文）。
        if old in new:
            already, can_apply = new in text, old in text
        else:
            can_apply, already = old in text, new in text
        if old in new and already:
            print(f"  [skip]    {rel}: {desc}（已应用）")
            skipped += 1
        elif can_apply:
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            print(f"  [applied] {rel}: {desc}")
            applied += 1
        elif already:
            print(f"  [skip]    {rel}: {desc}（已应用）")
            skipped += 1
        else:
            print(f"  [FAILED]  {rel}: {desc}（找不到原文，请核对源码版本）")
            failed += 1

    print(f"\napplied={applied} skipped={skipped} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
