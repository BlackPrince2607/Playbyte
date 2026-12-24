import type { FeedGame, FeedItem } from "../../api";
import { hydrateLocallyExhaustedGames, setLocallyExhaustedGame } from "../../lib/exhaustedFeedGames";

export { dropExhaustedAhead, hydrateLocallyExhaustedGames, isLocallyExhaustedGame } from "../../lib/exhaustedFeedGames";
import { inventoryExhausted } from "../content/questionInventory";
import { selectItems } from "../content/query";
import { ODD_STRATEGIES } from "../engines/odd-one-out/logic/engine";
import { resolveGame } from "../core/resolve";
import { engineRegistry } from "../engines";
import { registerEngines } from "../engines/manifest";
import { LEGACY_REPLACEMENTS } from "../engines/replacements";
import { loadContent } from "./content";
import { loadQuestionHistory, onQuestionHistoryChange } from "./questionHistory";

const CONTENT_ENGINES = new Set([
  "guess",
  "emoji_guess",
  "fact_fake",
  "odd_one_out",
  "choice",
  "spot_difference",
  "word_search",
]);

const listeners = new Set<() => void>();
let checking: Promise<void> | null = null;
let queued: FeedItem[] | null = null;

export function onFeedExhaustionChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function contentGame(game: FeedGame): boolean {
  const engine = game.engine ?? "";
  if (!CONTENT_ENGINES.has(engine)) return false;
  if (engine === "odd_one_out" && (game.variation === "numbers" || game.variation === "lookalike")) return false;
  return true;
}

async function gameExhausted(game: FeedGame): Promise<boolean> {
  registerEngines();
  const resolved = resolveGame(game, {
    hasEngine: (id) => engineRegistry.has(id),
    replacements: LEGACY_REPLACEMENTS,
  });
  if (resolved.kind !== "sdk") return false;
  const { gameKeyAvailable } = await import("../../lib/categoryAvailability");
  if (!gameKeyAvailable(game.key)) return true;
  const definition = resolved.definition;
  const mod = await engineRegistry.load(definition.engine);
  const checked = mod.engine.checkDefinition(definition);
  if (!checked.ok) return false;
  const needs = mod.engine.contentNeeds(checked.value);
  if (!needs.length) return false;
  // Same loader as play: remote or cached database content, otherwise the bundled pack.
  const content = await loadContent(needs, checked.value, { assetBudgetMs: 0 });
  const ids = new Set<string>();
  for (const need of needs) {
    const categories = definition.engine === "spot_difference" ? undefined : need.categories;
    const selected = selectItems(content, { types: need.types, categories });
    const strategy = definition.engine === "odd_one_out" ? ODD_STRATEGIES[definition.variation] : undefined;
    const playable = strategy?.toPool ? selected.filter((item) => strategy.toPool!(item) !== null) : selected;
    for (const item of playable) ids.add(item.id);
  }
  if (!ids.size) return false;
  const history = await loadQuestionHistory(definition.engine, definition.variation);
  return inventoryExhausted([...ids], history);
}

async function evaluate(items: FeedItem[]): Promise<void> {
  const games = new Map<string, FeedGame>();
  for (const item of items) {
    if (item.type === "mini_game" && contentGame(item)) games.set(item.key, item);
  }
  let changed = false;
  for (const game of games.values()) {
    const exhausted = await gameExhausted(game).catch(() => false);
    if (setLocallyExhaustedGame(game.key, exhausted)) changed = true;
  }
  if (changed) {
    for (const listener of listeners) listener();
  }
}

let latestItems: FeedItem[] = [];
let historyHook = false;

/** Check content-game cards in the feed against the questions the player can still see. */
export function refreshFeedExhaustion(items: FeedItem[]): void {
  latestItems = items;
  if (!historyHook) {
    historyHook = true;
    onQuestionHistoryChange(() => refreshFeedExhaustion(latestItems));
  }
  queued = items;
  if (checking) return;
  checking = (async () => {
    while (queued) {
      const next = queued;
      queued = null;
      await evaluate(next);
    }
  })().finally(() => {
    checking = null;
  });
}

/** Load cached exhaustion, then finish the live check before the feed presents games. */
export async function ensureFeedExhaustion(items: FeedItem[]): Promise<void> {
  await hydrateLocallyExhaustedGames();
  refreshFeedExhaustion(items);
  while (checking) await checking;
}