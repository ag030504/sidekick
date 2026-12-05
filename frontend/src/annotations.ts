/** Draws CheckResult annotations onto an overlay canvas scaled to an object-fit: contain video. */

import rough from "roughjs";
import type { Annotation } from "./types";

const COORD_MAX = 1000;
const STROKE_COLOR = "#d0312d";
const STROKE_WIDTH = 4;
const ROUGHNESS = 1.5;
const BOWING = 1.2;
const LABEL_BG = "rgba(250, 246, 238, 0.94)";
const LABEL_BORDER = "#d0312d";
const LABEL_TEXT = "#1d1b19";
const POINT_DIAMETER = 34;
const POINT_RADIUS = POINT_DIAMETER / 2;
const ARROW_HEAD_LEN = 18;
const ARROW_HEAD_ANGLE = Math.PI / 6;

type VideoRect = {
  offsetX: number;
  offsetY: number;
  width: number;
  height: number;
};

function getContainedVideoRect(video: HTMLVideoElement): VideoRect | null {
  const boxW = video.clientWidth;
  const boxH = video.clientHeight;
  if (boxW === 0 || boxH === 0) return null;

  const vw = video.videoWidth || boxW;
  const vh = video.videoHeight || boxH;
  const scale = Math.min(boxW / vw, boxH / vh);
  const width = vw * scale;
  const height = vh * scale;
  return {
    offsetX: (boxW - width) / 2,
    offsetY: (boxH - height) / 2,
    width,
    height,
  };
}

function drawLabel(
  ctx: CanvasRenderingContext2D,
  label: string,
  anchorX: number,
  anchorY: number,
  maxW: number,
  maxH: number,
): void {
  const padX = 10;
  const padY = 6;
  const radius = 6;
  ctx.font = "700 17px system-ui, -apple-system, sans-serif";
  ctx.textBaseline = "top";
  const textW = ctx.measureText(label).width;
  const boxW = textW + padX * 2;
  const boxH = 21 + padY * 2;

  const x = Math.min(Math.max(4, anchorX), Math.max(4, maxW - boxW - 4));
  const y = Math.min(Math.max(4, anchorY), Math.max(4, maxH - boxH - 4));

  ctx.save();
  ctx.beginPath();
  ctx.roundRect(x, y, boxW, boxH, radius);
  ctx.fillStyle = LABEL_BG;
  ctx.fill();
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = LABEL_BORDER;
  ctx.stroke();

  ctx.fillStyle = LABEL_TEXT;
  ctx.fillText(label, x + padX, y + padY);
  ctx.restore();
}

export function drawAnnotations(
  canvas: HTMLCanvasElement,
  video: HTMLVideoElement,
  annotations: Annotation[],
): void {
  const boxW = video.clientWidth;
  const boxH = video.clientHeight;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const dpr = window.devicePixelRatio || 1;
  const targetW = Math.round(boxW * dpr);
  const targetH = Math.round(boxH * dpr);
  if (canvas.width !== targetW || canvas.height !== targetH) {
    canvas.width = targetW;
    canvas.height = targetH;
  }

  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, boxW, boxH);

  if (annotations.length === 0) return;

  const rect = getContainedVideoRect(video);
  if (!rect) return;

  const toX = (val: number) => rect.offsetX + (val / COORD_MAX) * rect.width;
  const toY = (val: number) => rect.offsetY + (val / COORD_MAX) * rect.height;

  const rc = rough.canvas(canvas);
  const penOptions = {
    stroke: STROKE_COLOR,
    strokeWidth: STROKE_WIDTH,
    roughness: ROUGHNESS,
    bowing: BOWING,
  };

  ctx.lineCap = "round";
  ctx.lineJoin = "round";

  annotations.forEach((ann, index) => {
    // Deterministic seed keeps hand-drawn strokes steady across resize redraws.
    const seed = index + 1;

    if (ann.kind === "point" && ann.x !== null && ann.y !== null) {
      const cx = toX(ann.x);
      const cy = toY(ann.y);
      rc.circle(cx, cy, POINT_DIAMETER, { ...penOptions, seed });
      drawLabel(ctx, ann.label, cx + POINT_RADIUS + 8, cy - 14, boxW, boxH);
    } else if (ann.kind === "box" && ann.box && ann.box.length === 4) {
      const [ymin, xmin, ymax, xmax] = ann.box;
      const x = toX(xmin);
      const y = toY(ymin);
      const w = toX(xmax) - x;
      const h = toY(ymax) - y;
      rc.rectangle(x, y, w, h, { ...penOptions, seed });
      drawLabel(ctx, ann.label, x, y - 38, boxW, boxH);
    } else if (ann.kind === "arrow" && ann.start && ann.end) {
      const x1 = toX(ann.start.x);
      const y1 = toY(ann.start.y);
      const x2 = toX(ann.end.x);
      const y2 = toY(ann.end.y);
      const angle = Math.atan2(y2 - y1, x2 - x1);
      const head1X = x2 - ARROW_HEAD_LEN * Math.cos(angle - ARROW_HEAD_ANGLE);
      const head1Y = y2 - ARROW_HEAD_LEN * Math.sin(angle - ARROW_HEAD_ANGLE);
      const head2X = x2 - ARROW_HEAD_LEN * Math.cos(angle + ARROW_HEAD_ANGLE);
      const head2Y = y2 - ARROW_HEAD_LEN * Math.sin(angle + ARROW_HEAD_ANGLE);

      rc.line(x1, y1, x2, y2, { ...penOptions, seed });
      rc.line(head1X, head1Y, x2, y2, { ...penOptions, seed: seed + 101 });
      rc.line(head2X, head2Y, x2, y2, { ...penOptions, seed: seed + 202 });
      drawLabel(
        ctx,
        ann.label,
        (x1 + x2) / 2 + 10,
        (y1 + y2) / 2 - 16,
        boxW,
        boxH,
      );
    }
  });
}
