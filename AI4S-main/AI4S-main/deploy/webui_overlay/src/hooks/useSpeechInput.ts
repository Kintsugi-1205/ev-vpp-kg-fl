/**
 * 语音输入 Hook（AI4S overlay 新增，非 nanobot 官方文件）。
 *
 * MediaRecorder 录音（Chrome/Edge 为 webm/opus，Safari 为 mp4/AAC）→
 * 上传碳积分 API（:8080）POST /api/stt（本地 faster-whisper 转写）→
 * 文本经 onTranscript 回调。
 *
 * 不用 Web Speech API 的 SpeechRecognition：其识别依赖 Google 语音
 * 服务，在国内网络不可达，start 后总是静默失败。
 */

import { useCallback, useEffect, useRef, useState } from "react";

import { CARBON_API_BASE } from "@/lib/ev-bridge";

/** 按浏览器支持度优先选 webm/opus（faster-whisper 经 PyAV 直接解码）。 */
const PREFERRED_MIME_TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];

function pickMimeType(): string | undefined {
  if (typeof MediaRecorder === "undefined") return undefined;
  return PREFERRED_MIME_TYPES.find((type) => MediaRecorder.isTypeSupported(type));
}

export interface UseSpeechInputResult {
  /** 当前浏览器是否支持录音（MediaRecorder + getUserMedia）。 */
  supported: boolean;
  /** 是否正在录音。 */
  listening: boolean;
  /** 录音已结束，正在等待后端转写。 */
  transcribing: boolean;
  /** 开始录音；再次调用 stop 结束并转写。 */
  start: () => void;
  /** 结束录音并上传转写；结果经 onTranscript 回调。 */
  stop: () => void;
}

export function useSpeechInput(
  onTranscript: (text: string) => void,
  onError?: (message: string) => void,
): UseSpeechInputResult {
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const abortedRef = useRef(false);
  const transcriptRef = useRef(onTranscript);
  const errorRef = useRef(onError);
  transcriptRef.current = onTranscript;
  errorRef.current = onError;

  const supported =
    typeof navigator !== "undefined" &&
    !!navigator.mediaDevices?.getUserMedia &&
    typeof MediaRecorder !== "undefined";

  const transcribe = useCallback(async (blob: Blob) => {
    setTranscribing(true);
    try {
      const form = new FormData();
      const ext = blob.type.includes("mp4") ? "mp4" : "webm";
      form.append("audio", blob, `voice.${ext}`);
      const resp = await fetch(`${CARBON_API_BASE}/api/stt`, {
        method: "POST",
        body: form,
      });
      if (!resp.ok) throw new Error(`STT HTTP ${resp.status}`);
      const data = (await resp.json()) as { text?: string };
      const text = (data.text ?? "").trim();
      if (text) {
        transcriptRef.current(text);
      } else {
        errorRef.current?.("未识别到语音内容，请重试");
      }
    } catch {
      errorRef.current?.("语音转写失败：请确认碳积分 API（:8080）已启动");
    } finally {
      setTranscribing(false);
    }
  }, []);

  const start = useCallback(() => {
    if (!supported || recorderRef.current) return;
    void navigator.mediaDevices
      .getUserMedia({ audio: true })
      .then((stream) => {
        const mimeType = pickMimeType();
        const recorder = new MediaRecorder(
          stream,
          mimeType ? { mimeType } : undefined,
        );
        const chunks: BlobPart[] = [];
        recorder.ondataavailable = (event) => {
          if (event.data.size > 0) chunks.push(event.data);
        };
        recorder.onstop = () => {
          stream.getTracks().forEach((track) => track.stop());
          recorderRef.current = null;
          setListening(false);
          if (abortedRef.current || chunks.length === 0) return;
          void transcribe(new Blob(chunks, { type: recorder.mimeType }));
        };
        abortedRef.current = false;
        recorderRef.current = recorder;
        setListening(true);
        recorder.start();
      })
      .catch(() => {
        errorRef.current?.("麦克风不可用或未授权");
      });
  }, [supported, transcribe]);

  const stop = useCallback(() => {
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") recorder.stop();
  }, []);

  useEffect(() => {
    return () => {
      // 卸载时丢弃录音，不再触发转写回调
      abortedRef.current = true;
      const recorder = recorderRef.current;
      if (recorder && recorder.state !== "inactive") recorder.stop();
      recorderRef.current = null;
    };
  }, []);

  return { supported, listening, transcribing, start, stop };
}
