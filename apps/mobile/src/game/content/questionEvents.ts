import type { GameEvent } from "../analytics/events";

/** Engine events that mean the player answered or completed that question. Timeouts are excluded. */
const ANSWERED_EVENTS = new Set(["quiz_answer", "choice_pick", "spot_found", "ws_found", "connect_pair"]);

export function connectPairId(variation: string, round: number, color: number, seed = ""): string {
  return `connect.${variation}.${seed || "board"}.r${round}.c${color}`;
}

export function answeredQuestionId(event: GameEvent): string | null {
  if (event.type !== "ENGINE" || !event.name || !ANSWERED_EVENTS.has(event.name)) return null;
  const props = event.props;
  if (!props) return null;
  for (const key of ["item", "itemId", "contentId", "contentItemId"]) {
    const value = props[key];
    if (typeof value === "string" && value) return value;
  }
  if (event.name === "connect_pair" && typeof props.color === "number" && Number.isFinite(props.color)) {
    return connectPairId(event.variation, event.round, props.color, event.seed);
  }
  return null;
}

/** Split an emoji clue into visible graphemes, keeping variation selectors with their emoji. */
export function emojiGraphemes(value: string): string[] {
  const segmenter = (
    Intl as unknown as {
      Segmenter?: new (
        locale?: string,
        options?: { granularity: string },
      ) => { segment(input: string): Iterable<{ segment: string }> };
    }
  ).Segmenter;
  if (segmenter) {
    return [...new segmenter(undefined, { granularity: "grapheme" }).segment(value)]
      .map((part) => part.segment)
      .filter((part) => part.trim());
  }
  const out: string[] = [];
  for (const char of Array.from(value)) {
    const code = char.codePointAt(0) ?? 0;
    const joinsPrevious = code === 0xfe0f || code === 0xfe0e || code === 0x200d || (code >= 0x1f3fb && code <= 0x1f3ff);
    if (joinsPrevious && out.length) {
      out[out.length - 1] += char;
      continue;
    }
    if (out.length && out[out.length - 1]!.endsWith("\u200d")) {
      out[out.length - 1] += char;
      continue;
    }
    if (!char.trim()) continue;
    out.push(char);
  }
  return out;
}
