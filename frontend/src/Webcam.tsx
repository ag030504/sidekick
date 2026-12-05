import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { motion } from "motion/react";
import { drawAnnotations } from "./annotations";
import {
  CAMERA_IDEAL_HEIGHT,
  CAMERA_IDEAL_WIDTH,
  CAMERA_STORAGE_KEY,
} from "./config";
import type { Annotation } from "./types";

type Props = {
  videoRef: RefObject<HTMLVideoElement | null>;
  annotations?: Annotation[];
};

function cameraErrorMessage(err: unknown): string {
  if (err instanceof DOMException && err.name === "NotAllowedError") {
    return "Camera blocked. Allow camera access in the browser's address bar, then reload.";
  }
  if (err instanceof DOMException && err.name === "NotFoundError") {
    return "No camera found. Plug one in or pick another below.";
  }
  return "Could not start the camera. Pick another one or reload.";
}

/** Live camera preview with a picker, so the iPhone Continuity Camera can be chosen. */
export default function Webcam({ videoRef, annotations = [] }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [cameras, setCameras] = useState<MediaDeviceInfo[]>([]);
  const [cameraId, setCameraId] = useState<string>(
    () => localStorage.getItem(CAMERA_STORAGE_KEY) ?? "",
  );
  const [error, setError] = useState<string | null>(null);

  const refreshCameras = useCallback(async () => {
    const devices = await navigator.mediaDevices.enumerateDevices();
    setCameras(devices.filter((device) => device.kind === "videoinput"));
  }, []);

  useEffect(() => {
    navigator.mediaDevices.addEventListener("devicechange", refreshCameras);
    return () =>
      navigator.mediaDevices.removeEventListener(
        "devicechange",
        refreshCameras,
      );
  }, [refreshCameras]);

  useEffect(() => {
    let stream: MediaStream | null = null;
    let cancelled = false;
    const size = {
      width: { ideal: CAMERA_IDEAL_WIDTH },
      height: { ideal: CAMERA_IDEAL_HEIGHT },
    };
    const video = cameraId ? { ...size, deviceId: { exact: cameraId } } : size;

    navigator.mediaDevices
      .getUserMedia({ video, audio: false })
      .then(async (started) => {
        if (cancelled) {
          started.getTracks().forEach((track) => track.stop());
          return;
        }
        stream = started;
        if (videoRef.current) videoRef.current.srcObject = started;
        setError(null);
        // Camera labels are only readable after permission is granted.
        await refreshCameras();
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (cameraId) {
          // The saved camera is gone (e.g. the iPhone disconnected): fall back to the default.
          localStorage.removeItem(CAMERA_STORAGE_KEY);
          setCameraId("");
          return;
        }
        setError(cameraErrorMessage(err));
      });

    return () => {
      cancelled = true;
      stream?.getTracks().forEach((track) => track.stop());
    };
  }, [cameraId, videoRef, refreshCameras]);

  useEffect(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;

    const redraw = () => drawAnnotations(canvas, video, annotations);
    redraw();

    const observer = new ResizeObserver(redraw);
    observer.observe(video);
    video.addEventListener("loadedmetadata", redraw);
    return () => {
      observer.disconnect();
      video.removeEventListener("loadedmetadata", redraw);
    };
  }, [annotations, videoRef]);

  function pickCamera(id: string) {
    localStorage.setItem(CAMERA_STORAGE_KEY, id);
    setCameraId(id);
  }

  const hasAnnotations = annotations.length > 0;
  const annotationKey = hasAnnotations ? JSON.stringify(annotations) : "empty";

  return (
    <div className="panel">
      <div className="panel-label">You</div>
      {/* Not mirrored: the camera looks down at the paper, and a mirror would flip the writing. */}
      <div className="video-stage">
        <video
          className="video-frame"
          ref={videoRef}
          autoPlay
          playsInline
          muted
        />
        <motion.canvas
          key={annotationKey}
          className="annotation-canvas"
          ref={canvasRef}
          initial={hasAnnotations ? { opacity: 0 } : false}
          animate={{ opacity: hasAnnotations ? 1 : 0 }}
          transition={{ duration: 0.3, ease: "easeOut" }}
        />
      </div>
      {error && <p className="error">{error}</p>}
      <label className="camera-picker">
        Camera
        <select
          value={cameraId}
          onChange={(event) => pickCamera(event.target.value)}
        >
          <option value="">Default camera</option>
          {cameras.map((camera, index) => (
            <option key={camera.deviceId} value={camera.deviceId}>
              {camera.label || `Camera ${index + 1}`}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
