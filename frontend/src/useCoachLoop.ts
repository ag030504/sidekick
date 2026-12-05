/** Captures webcam frames into a ring buffer, watches motion, and triggers /api/check on pauses. */

import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { ApiError, checkFrames } from "./api";
import {
  CAPTURE_INTERVAL_MS,
  CHECK_FRAME_COUNT,
  FRAME_BUFFER_SIZE,
  FRAME_JPEG_QUALITY,
  FRAME_MAX_SIDE_PX,
  MAX_GAP_MS,
  MOTION_HEIGHT,
  MOTION_HIGH_THRESHOLD,
  MOTION_WIDTH,
  STILL_MS,
  STILL_THRESHOLD,
} from "./config";
import type { CheckResult } from "./types";

type Options = {
  active: boolean;
  paused?: boolean;
  videoRef: RefObject<HTMLVideoElement | null>;
  videoId: string | null;
  step: number;
  onResult: (result: CheckResult) => void;
  onError: (message: string) => void;
};

export type CoachLoopState = {
  motion: number;
  looking: boolean;
  bufferedFrames: number;
  getRecentFrames: () => Blob[];
};

function canvasToJpegBlob(canvas: HTMLCanvasElement): Promise<Blob | null> {
  return new Promise((resolve) => {
    canvas.toBlob(resolve, "image/jpeg", FRAME_JPEG_QUALITY);
  });
}

function captureFrameBlob(
  video: HTMLVideoElement,
  canvas: HTMLCanvasElement,
): Promise<Blob | null> {
  const vw = video.videoWidth;
  const vh = video.videoHeight;
  if (vw === 0 || vh === 0) return Promise.resolve(null);

  const longest = Math.max(vw, vh);
  const scale = longest > FRAME_MAX_SIDE_PX ? FRAME_MAX_SIDE_PX / longest : 1;
  const width = Math.max(1, Math.round(vw * scale));
  const height = Math.max(1, Math.round(vh * scale));

  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const ctx = canvas.getContext("2d");
  if (!ctx) return Promise.resolve(null);
  ctx.drawImage(video, 0, 0, width, height);
  return canvasToJpegBlob(canvas);
}

function extractGrayscale(
  video: HTMLVideoElement,
  canvas: HTMLCanvasElement,
): Uint8Array | null {
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  ctx.drawImage(video, 0, 0, MOTION_WIDTH, MOTION_HEIGHT);
  const rgba = ctx.getImageData(0, 0, MOTION_WIDTH, MOTION_HEIGHT).data;
  const gray = new Uint8Array(MOTION_WIDTH * MOTION_HEIGHT);
  for (let i = 0, p = 0; i < gray.length; i++, p += 4) {
    // Fast integer luminance approximation (ITU-R BT.601).
    gray[i] = (rgba[p] * 77 + rgba[p + 1] * 150 + rgba[p + 2] * 29) >> 8;
  }
  return gray;
}

function meanAbsDiff(a: Uint8Array, b: Uint8Array): number {
  let sum = 0;
  for (let i = 0; i < a.length; i++) {
    sum += Math.abs(a[i] - b[i]);
  }
  return sum / a.length;
}

export function useCoachLoop({
  active,
  paused = false,
  videoRef,
  videoId,
  step,
  onResult,
  onError,
}: Options): CoachLoopState {
  const [motion, setMotion] = useState(0);
  const [looking, setLooking] = useState(false);
  const [bufferedFrames, setBufferedFrames] = useState(0);

  const bufferRef = useRef<Blob[]>([]);
  const pausedRef = useRef(paused);
  const onResultRef = useRef(onResult);
  const onErrorRef = useRef(onError);
  pausedRef.current = paused;
  onResultRef.current = onResult;
  onErrorRef.current = onError;

  const getRecentFrames = useCallback(
    () => bufferRef.current.slice(-CHECK_FRAME_COUNT),
    [],
  );

  useEffect(() => {
    if (!active || !videoId) {
      bufferRef.current = [];
      setMotion(0);
      setLooking(false);
      setBufferedFrames(0);
      return;
    }

    let cancelled = false;
    let tickBusy = false;
    let inFlight = false;
    let sawHighMotion = false;
    let stillSinceMs: number | null = null;
    let lastSentAtMs = Date.now();
    let prevGray: Uint8Array | null = null;
    bufferRef.current = [];

    const frameCanvas = document.createElement("canvas");
    const motionCanvas = document.createElement("canvas");
    motionCanvas.width = MOTION_WIDTH;
    motionCanvas.height = MOTION_HEIGHT;

    async function sendCheck(framesToSend: Blob[]) {
      inFlight = true;
      setLooking(true);
      try {
        const result = await checkFrames(framesToSend, videoId as string, step);
        if (!cancelled) {
          onResultRef.current(result);
        }
      } catch (err) {
        if (!cancelled) {
          onErrorRef.current(
            err instanceof ApiError
              ? err.message
              : "Could not check frames. Will keep watching.",
          );
        }
      } finally {
        inFlight = false;
        if (!cancelled) {
          setLooking(false);
        }
      }
    }

    async function tick() {
      if (cancelled || tickBusy) return;
      const video = videoRef.current;
      if (
        !video ||
        video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA ||
        video.videoWidth === 0
      ) {
        return;
      }

      tickBusy = true;
      try {
        const [blob, currGray] = await Promise.all([
          captureFrameBlob(video, frameCanvas),
          Promise.resolve(extractGrayscale(video, motionCanvas)),
        ]);
        if (cancelled) return;

        if (blob) {
          const buffer = bufferRef.current;
          buffer.push(blob);
          if (buffer.length > FRAME_BUFFER_SIZE) {
            buffer.shift();
          }
          setBufferedFrames(buffer.length);
        }

        if (!currGray) return;

        const diff = prevGray ? meanAbsDiff(currGray, prevGray) : 0;
        prevGray = currGray;
        setMotion(diff);

        if (pausedRef.current) {
          sawHighMotion = false;
          stillSinceMs = null;
          return;
        }

        const now = Date.now();
        if (diff >= MOTION_HIGH_THRESHOLD) {
          sawHighMotion = true;
        }
        if (diff < STILL_THRESHOLD) {
          if (stillSinceMs === null) stillSinceMs = now;
        } else {
          stillSinceMs = null;
        }

        if (inFlight || bufferRef.current.length < CHECK_FRAME_COUNT) return;

        const pausedAfterMotion =
          sawHighMotion &&
          stillSinceMs !== null &&
          now - stillSinceMs >= STILL_MS;
        const movingTooLong =
          diff >= STILL_THRESHOLD && now - lastSentAtMs >= MAX_GAP_MS;

        if (pausedAfterMotion || movingTooLong) {
          sawHighMotion = false;
          stillSinceMs = null;
          lastSentAtMs = now;
          const lastFrames = bufferRef.current.slice(-CHECK_FRAME_COUNT);
          void sendCheck(lastFrames);
        }
      } finally {
        tickBusy = false;
      }
    }

    const timer = window.setInterval(() => {
      void tick();
    }, CAPTURE_INTERVAL_MS);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [active, videoId, step, videoRef]);

  return { motion, looking, bufferedFrames, getRecentFrames };
}
