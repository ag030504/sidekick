import { useCallback, useEffect, useState, type RefObject } from "react";
import {
  CAMERA_IDEAL_HEIGHT,
  CAMERA_IDEAL_WIDTH,
  CAMERA_STORAGE_KEY,
} from "./config";

type Props = {
  videoRef: RefObject<HTMLVideoElement | null>;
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
export default function Webcam({ videoRef }: Props) {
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

  function pickCamera(id: string) {
    localStorage.setItem(CAMERA_STORAGE_KEY, id);
    setCameraId(id);
  }

  return (
    <div className="panel">
      <div className="panel-label">You</div>
      {/* Not mirrored: the camera looks down at the paper, and a mirror would flip the writing. */}
      <video
        className="video-frame"
        ref={videoRef}
        autoPlay
        playsInline
        muted
      />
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
