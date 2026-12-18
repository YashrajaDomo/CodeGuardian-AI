import { animate, useReducedMotion } from "framer-motion";
import { useEffect, useRef, useState } from "react";

interface Props {
  value: number;
  format?: (n: number) => string;
  duration?: number;
}

/** Animated number; renders the final value immediately when reduced motion is requested. */
export function CountUp({ value, format = (n) => Math.round(n).toLocaleString(), duration = 1.1 }: Props) {
  const reduce = useReducedMotion();
  const [display, setDisplay] = useState(reduce ? value : 0);
  const from = useRef(0);

  useEffect(() => {
    if (reduce) {
      setDisplay(value);
      from.current = value;
      return;
    }
    const controls = animate(from.current, value, {
      duration,
      ease: [0.16, 1, 0.3, 1],
      onUpdate: (v) => setDisplay(v),
    });
    from.current = value;
    return () => controls.stop();
  }, [value, reduce, duration]);

  return (
    <span className="num" aria-label={format(value)}>
      <span aria-hidden="true">{format(display)}</span>
    </span>
  );
}
