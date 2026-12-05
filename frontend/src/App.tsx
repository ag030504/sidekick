import { useEffect, useState } from "react";
import { fetchHealth } from "./api";

type HealthState = "checking" | "ok" | "down";

export default function App() {
  const [health, setHealth] = useState<HealthState>("checking");

  useEffect(() => {
    fetchHealth()
      .then((ok) => setHealth(ok ? "ok" : "down"))
      .catch(() => setHealth("down"));
  }, []);

  return (
    <main className="app">
      <h1>Sidekick</h1>
      <p className={`health health-${health}`}>Sidekick backend: {health}</p>
    </main>
  );
}
