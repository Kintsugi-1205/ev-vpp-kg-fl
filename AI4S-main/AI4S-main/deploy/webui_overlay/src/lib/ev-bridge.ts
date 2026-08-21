/**
 * EV 定制桥接模块（AI4S overlay 新增，非 nanobot 官方文件）。
 *
 * 职责：
 * - registerEvSender / sendEvMessage：StationCards 卡片点击 → ThreadShell
 *   现有 WS 发送通道（避免 props 层层透传的大 patch）；
 * - speakText / stopSpeech：后端 edge-tts（carbon API :8080）朗读，
 *   失败时自动降级浏览器 speechSynthesis；
 * - CARBON_API_BASE：碳积分 / TTS / STT API 基址。
 */

// 碳积分/AR/TTS/STT API 基址：
// - 经 window.__CARBON_API_BASE__ 显式注入（如独立 carbon-api 主机）；
// - 直连 nanobot webui(:8765) 时，carbon-api 在同机 :8080（不同端口）；
// - 经 caddy/隧道同源访问时用相对 ""（/api 与页面同源）。
function _detectCarbonBase(): string {
  if (typeof window === "undefined") return "";
  const w = window as unknown as { __CARBON_API_BASE__?: string };
  if (w.__CARBON_API_BASE__) return w.__CARBON_API_BASE__;
  return window.location.port === "8765" ? "http://127.0.0.1:8080" : "";
}
export const CARBON_API_BASE: string = _detectCarbonBase();

export type EvSendFn = (content: string) => void;

let evSender: EvSendFn | null = null;

/** ThreadShell 挂载时注册发送函数，返回清理函数。 */
export function registerEvSender(fn: EvSendFn): () => void {
  evSender = fn;
  return () => {
    if (evSender === fn) evSender = null;
  };
}

/** 经聊天通道发送一条用户消息；无活跃会话时返回 false。 */
export function sendEvMessage(content: string): boolean {
  if (!evSender) return false;
  evSender(content);
  return true;
}

let currentAudio: HTMLAudioElement | null = null;

/** 停止当前朗读（后端音频 + 浏览器合成一并取消）。 */
export function stopSpeech(): void {
  if (currentAudio) {
    currentAudio.pause();
    currentAudio = null;
  }
  if (typeof window !== "undefined" && "speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
}

/** 去掉 markdown 标记，留出适合朗读的纯文本（后端限 600 字）。 */
function toSpeakable(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, "")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/[#*`>_~|]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 600);
}

/**
 * 朗读文本：优先 POST 后端 /api/tts 取 MP3 播放；
 * 接口不可用（未启动 / 503 / 网络错误）时降级 speechSynthesis。
 */
export async function speakText(text: string): Promise<void> {
  const clean = toSpeakable(text);
  if (!clean) return;
  stopSpeech();
  try {
    const resp = await fetch(`${CARBON_API_BASE}/api/tts`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: clean }),
    });
    if (!resp.ok) throw new Error(`TTS HTTP ${resp.status}`);
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    await new Promise<void>((resolve, reject) => {
      const audio = new Audio(url);
      currentAudio = audio;
      audio.onended = () => {
        URL.revokeObjectURL(url);
        if (currentAudio === audio) currentAudio = null;
        resolve();
      };
      audio.onerror = () => {
        URL.revokeObjectURL(url);
        if (currentAudio === audio) currentAudio = null;
        reject(new Error("audio playback failed"));
      };
      audio.play().catch(reject);
    });
  } catch {
    await speakWithBrowser(clean);
  }
}

function speakWithBrowser(text: string): Promise<void> {
  return new Promise((resolve) => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      resolve();
      return;
    }
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "zh-CN";
    utterance.onend = () => resolve();
    utterance.onerror = () => resolve();
    window.speechSynthesis.speak(utterance);
  });
}
