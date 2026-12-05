import { formatTime } from "./time";
import type { Step } from "./types";

type Props = {
  steps: Step[];
  currentIndex: number;
  completedSteps: ReadonlySet<number>;
  onSelect: (index: number) => void;
};

export default function StepList({
  steps,
  currentIndex,
  completedSteps,
  onSelect,
}: Props) {
  return (
    <ol className="step-list">
      {steps.map((step, index) => {
        const isCurrent = index === currentIndex;
        const isDone = completedSteps.has(step.step);
        const className = [
          "step",
          isCurrent ? "step-current" : "",
          isDone ? "step-done" : "",
        ]
          .filter(Boolean)
          .join(" ");

        return (
          <li key={step.step}>
            <button
              type="button"
              className={className}
              aria-current={isCurrent ? "step" : undefined}
              onClick={() => onSelect(index)}
            >
              <span className="step-number">
                {isDone ? "✓" : step.step}
              </span>
              <span className="step-text" title={step.instruction}>
                {step.instruction}
              </span>
              <span className="step-time">
                {formatTime(step.start_sec)} to {formatTime(step.end_sec)}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}
