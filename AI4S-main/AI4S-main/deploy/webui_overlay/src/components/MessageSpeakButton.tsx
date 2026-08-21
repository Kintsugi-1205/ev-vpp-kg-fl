/**
 * 消息朗读按钮（AI4S overlay 新增，非 nanobot 官方文件）。
 *
 * 出现在 assistant 消息 footer（复制按钮旁）：点击后经 ev-bridge
 * 调后端 edge-tts 播放，接口失败自动降级浏览器 speechSynthesis；
 * 播放中再次点击可停止。
 */

import { useEffect, useRef, useState } from "react";
import { Loader2, Square, Volume2 } from "lucide-react";

import { speakText, stopSpeech } from "@/lib/ev-bridge";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

type SpeakState = "idle" | "loading" | "playing";

export function MessageSpeakButton({ content }: { content: string }) {
  const [state, setState] = useState<SpeakState>("idle");
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      stopSpeech();
    };
  }, []);

  const handleClick = async () => {
    if (state !== "idle") {
      stopSpeech();
      setState("idle");
      return;
    }
    setState("loading");
    // speakText 内部：拿到音频开始播放后才 resolve/结束
    const timer = window.setTimeout(() => {
      if (mountedRef.current) setState("playing");
    }, 400);
    try {
      await speakText(content);
    } finally {
      window.clearTimeout(timer);
      if (mountedRef.current) setState("idle");
    }
  };

  const label = state === "idle" ? "朗读" : "停止朗读";

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          onClick={handleClick}
          aria-label={label}
          className={cn(
            "touch-target inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full",
            "transition-colors hover:bg-muted/55 hover:text-foreground",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            state !== "idle" && "text-emerald-600",
          )}
        >
          {state === "loading" ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : state === "playing" ? (
            <Square className="h-3.5 w-3.5" fill="currentColor" />
          ) : (
            <Volume2 className="h-4 w-4" />
          )}
        </button>
      </TooltipTrigger>
      <TooltipContent side="top" align="center">{label}</TooltipContent>
    </Tooltip>
  );
}
