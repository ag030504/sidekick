import { formatTime } from "./time";
import type { Step } from "./types";

type Props = {
  steps: Step[];
  currentIndex: number;
  onSelect: (index: number) => void;
};

export default function StepList({ steps, currentIndex, onSelect }: Props) {
  return (
    <ol className="step-list">
      {steps.map((step, index) => (
        <li key={step.step}>
          <button
            type="button"
            className={index === currentIndex ? "step step-current" : "step"}
            aria-current={index === currentIndex ? "step" : undefined}
            onClick={() => onSelect(index)}
          >
            <span className="step-number">{step.step}</span>
            <span className="step-text">{step.instruction}</span>
            <span className="step-time">
              {formatTime(step.start_sec)} to {formatTime(step.end_sec)}
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}
