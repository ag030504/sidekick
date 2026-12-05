import { useEffect, useRef, useState, type RefObject } from "react";
import { loadYouTubeApi, type YouTubePlayer } from "./youtube";

type Props = {
  videoId: string;
  playerRef: RefObject<YouTubePlayer | null>;
};

/** The embedded tutorial. The parent seeks it through playerRef. */
export default function TutorialPlayer({ videoId, playerRef }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    // YouTube replaces the element it is given with an iframe, so give it one React does not own.
    const host = document.createElement("div");
    container.appendChild(host);
    let player: YouTubePlayer | null = null;
    let cancelled = false;

    loadYouTubeApi()
      .then((api) => {
        if (cancelled) return;
        player = new api.Player(host, {
          videoId,
          width: "100%",
          height: "100%",
          playerVars: { playsinline: 1, rel: 0 },
          events: { onReady: () => (playerRef.current = player) },
        });
      })
      .catch((err: Error) => setError(err.message));

    return () => {
      cancelled = true;
      playerRef.current = null;
      player?.destroy();
      container.replaceChildren();
    };
  }, [videoId, playerRef]);

  return (
    <div className="panel">
      <div className="panel-label">Teacher</div>
      {error ? (
        <p className="error">{error}</p>
      ) : (
        <div className="video-frame" ref={containerRef} />
      )}
    </div>
  );
}
