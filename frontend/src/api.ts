/** Calls to the Sidekick backend. */

import { CHECK_TIMEOUT_MS, SCRIPT_TIMEOUT_MS } from "./config";
import type { ApiErrorBody, CheckResult, StepScript } from "./types";

/** An error with a message that is safe to show the user. */
export class ApiError extends Error {}

function isApiErrorBody(body: unknown): body is ApiErrorBody {
  return (
    typeof body === "object" &&
    body !== null &&
    "error" in body &&
    "message" in body
  );
}

async function errorFrom(response: Response): Promise<ApiError> {
  const body: unknown = await response.json().catch(() => null);
  if (isApiErrorBody(body)) return new ApiError(body.message);
  return new ApiError(
    `The server had a problem (${response.status}). Try again.`,
  );
}

export async function fetchScript(url: string): Promise<StepScript> {
  let response: Response;
  try {
    response = await fetch("/api/script", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
      signal: AbortSignal.timeout(SCRIPT_TIMEOUT_MS),
    });
  } catch {
    throw new ApiError(
      "Could not reach the server, or it took too long. Try again.",
    );
  }
  if (!response.ok) throw await errorFrom(response);
  return (await response.json()) as StepScript;
}

export async function checkFrames(
  frames: Blob[],
  videoId: string,
  step: number,
): Promise<CheckResult> {
  const form = new FormData();
  form.append("video_id", videoId);
  form.append("step", String(step));
  frames.forEach((blob, index) => {
    form.append("frames", blob, `frame_${index + 1}.jpg`);
  });

  let response: Response;
  try {
    response = await fetch("/api/check", {
      method: "POST",
      body: form,
      signal: AbortSignal.timeout(CHECK_TIMEOUT_MS),
    });
  } catch {
    throw new ApiError(
      "Could not reach the server to check your frames. Trying again shortly.",
    );
  }
  if (!response.ok) throw await errorFrom(response);
  return (await response.json()) as CheckResult;
}
