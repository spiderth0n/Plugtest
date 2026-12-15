import { square } from "./math.mjs";
import cfg from "./config.json";

export function hypot(a, b = 0) {
  return Math.sqrt(square(a) + square(b));
}

export const scale = (x, factor) => x * (factor ?? cfg.factor);
