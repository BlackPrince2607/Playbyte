from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import astuple, dataclass
from datetime import datetime


@dataclass(frozen=True)
class RankedItem:
    kind: str  # moment | mini_game
    id: str
    score: float
    engine: str = ""


@dataclass(frozen=True)
class FeedCursor:
    """Where the next page resumes. Each seed fixes one pass through that stream; offsets are
    positions within the pass. Opaque to clients.

    Streams are trivia (quiz), poll, and game so the page can cycle priority order
    trivia → game → poll without dumping one kind then the next.
    """

    quiz_seed: int
    quiz_offset: int
    poll_seed: int
    poll_offset: int
    game_seed: int
    game_offset: int
    # Next mix slot (0=trivia, 1=game, 2=poll). Older 6-part cursors restart at trivia.
    phase: int = 0
    # Start of this scrolling session, Unix microseconds (older cursors: seconds).
    session_start: int = 0

    def encode(self) -> str:
        return ".".join(str(v) for v in astuple(self))

    @classmethod
    def decode(cls, raw: str) -> FeedCursor | None:
        try:
            values = [int(v) for v in raw.split(".")]
        except ValueError:
            return None
        if len(values) not in (6, 7, 8) or min(values) < 0:
            return None
        if len(values) == 6:
            values.append(0)
        if len(values) == 7:
            values.append(0)
        # Reject unrepresentable Unix timestamps before datetime.fromtimestamp.
        if values[6] > 2 or values[7] > 253402300799999999:
            return None
        return cls(*values)


# Priority mix: trivia first, then a game, then a poll, then repeat.
_MIX_CYCLE = ("quiz", "game", "poll")


def mix_cycle() -> tuple[str, ...]:
    from app.modules.runtime_config.store import current_config

    cycle = tuple(current_config()["feed"]["mixCycle"])
    return cycle if len(cycle) == 3 else _MIX_CYCLE


def fill_page(
    *,
    rank_quizzes: Callable[[int], list[RankedItem]],
    rank_polls: Callable[[int], list[RankedItem]],
    rank_games: Callable[[int], list[RankedItem]],
    cursor: FeedCursor,
    exclude: set[str],
    limit: int,
    new_seed: Callable[[], int],
) -> tuple[list[RankedItem], FeedCursor | None]:
    """One page of the endless feed in priority mix order: trivia → game → poll → repeat.

    Empty slots are skipped (e.g. no quizzes left → game, poll, game, poll…). Moments and games
    show at most once per page; when a stream runs out it reshuffles with a new seed. The cursor
    is None only when there is nothing left to show at all.
    """
    q_seed, q_offset, p_seed, p_offset, g_seed, g_offset, phase, session_start = astuple(cursor)
    cycle = mix_cycle()
    phase %= len(cycle)
    quizzes = rank_quizzes(q_seed)
    polls = rank_polls(p_seed)
    games = rank_games(g_seed)
    quiz_pool = {m.id for m in quizzes} - exclude
    poll_pool = {m.id for m in polls} - exclude
    page: list[RankedItem] = []
    used: set[str] = set()
    games_shown = 0
    stalled = 0

    def next_from(
        seed: int,
        offset: int,
        rows: list[RankedItem],
        rank: Callable[[int], list[RankedItem]],
        pool: set[str],
    ) -> tuple[RankedItem | None, int, int, list[RankedItem]]:
        if not (pool - used):
            return None, seed, offset, rows
        # Finish the current pass. The stream ends there so later pages do not repeat cards.
        while offset < len(rows):
            item = rows[offset]
            offset += 1
            if item.id not in exclude and item.id not in used:
                return item, seed, offset, rows
        return None, seed, offset, rows

    def next_game() -> RankedItem | None:
        nonlocal g_seed, g_offset, games, games_shown
        if games_shown >= len(games) or not games:
            return None
        if g_offset >= len(games):
            return None
        g = games[g_offset]
        g_offset += 1
        return g

    while len(page) < limit:
        before = len(page)
        slot = cycle[phase % len(cycle)]
        phase += 1
        if slot == "quiz":
            item, q_seed, q_offset, quizzes = next_from(
                q_seed, q_offset, quizzes, rank_quizzes, quiz_pool
            )
            if item:
                page.append(item)
                used.add(item.id)
        elif slot == "poll":
            item, p_seed, p_offset, polls = next_from(
                p_seed, p_offset, polls, rank_polls, poll_pool
            )
            if item:
                page.append(item)
                used.add(item.id)
        else:
            game = next_game()
            if game:
                page.append(game)
                games_shown += 1

        if len(page) == before:
            stalled += 1
            if stalled >= len(cycle):
                break
        else:
            stalled = 0

    if not page:
        return page, None
    moments_left = q_offset < len(quizzes) or p_offset < len(polls)
    games_left = g_offset < len(games)
    if not moments_left and not games_left:
        return page, None
    return page, FeedCursor(
        q_seed, q_offset, p_seed, p_offset, g_seed, g_offset, phase % len(mix_cycle()), session_start
    )


def fill_priority_page(
    *,
    groups: list[tuple[list[RankedItem], list[RankedItem], list[RankedItem]]],
    cursor: FeedCursor,
    limit: int,
    skip_ids: set[str] | None = None,
) -> tuple[list[RankedItem], FeedCursor | None, bool]:
    """Serve priority groups in order, mixing trivia, games, and polls inside each group.

    Offsets count positions in the concatenated group streams, so a later page continues
    the same order and does not return cards from earlier pages.
    """
    q_seed, q_offset, p_seed, p_offset, g_seed, g_offset, phase, session_start = astuple(cursor)
    sequence: list[RankedItem] = []
    used: set[str] = set()
    for quizzes, polls, games in groups:
        queues = {"quiz": list(quizzes), "game": list(games), "poll": list(polls)}
        cycle = mix_cycle()
        slot = 0
        while any(queues.values()):
            name = cycle[slot % len(cycle)]
            slot += 1
            if not queues[name]:
                continue
            item = queues[name].pop(0)
            key = f"{item.kind}:{item.id}"
            if key in used:
                continue
            used.add(key)
            sequence.append(item)
    start = min(q_offset, len(sequence))
    skipped = skip_ids or set()
    page: list[RankedItem] = []
    next_offset = start
    while next_offset < len(sequence) and len(page) < limit:
        item = sequence[next_offset]
        next_offset += 1
        if item.kind == "moment" and item.id in skipped:
            continue
        page.append(item)
    # Today's new cards are the first group. Seen or skipped cards can still follow
    # after the viewer is caught up on that new set.
    new_ids = {item.id for item in (groups[0][0] + groups[0][1])} if groups else set()
    caught_up = not any(
        item.kind == "moment" and item.id in new_ids and item.id not in skipped
        for item in sequence[next_offset:]
    )
    if not page or next_offset >= len(sequence):
        return page, None, caught_up
    return page, FeedCursor(q_seed, next_offset, p_seed, p_offset, g_seed, g_offset, phase, session_start), caught_up


def diversify(items: list[RankedItem], category_of: Callable[[RankedItem], str], topic_of: Callable[[RankedItem], str]) -> list[RankedItem]:
    """Limit consecutive cards from one category to two and show each topic once."""
    pending = list(items)
    out: list[RankedItem] = []
    seen_topics: set[str] = set()
    while pending:
        pick = 0
        for index, item in enumerate(pending):
            topic = topic_of(item)
            if topic and topic in seen_topics:
                continue
            category = category_of(item)
            if len(out) >= 2 and category_of(out[-1]) == category and category_of(out[-2]) == category:
                continue
            pick = index
            break
        else:
            # Every remaining card repeats a topic or would extend a category run.
            remaining = [item for item in pending if not topic_of(item) or topic_of(item) not in seen_topics]
            if not remaining:
                break
            relaxed = None
            for index, item in enumerate(pending):
                if item in remaining:
                    relaxed = index
                    break
            if relaxed is None:
                break
            pick = relaxed
        item = pending.pop(pick)
        topic = topic_of(item)
        if topic:
            seen_topics.add(topic)
        out.append(item)
    return out


def weighted_score(
    *,
    freshness: float,
    interest: float,
    engagement: float,
    diversity: float,
    personalization: float,
) -> float:
    return (
        0.30 * freshness
        + 0.20 * interest
        + 0.20 * engagement
        + 0.15 * diversity
        + 0.15 * personalization
    )


def rotate_games[T](games: list[T], engine_of: Callable[[T], str | None], rng: random.Random) -> list[T]:
    """Round-robin across engines in a shuffled order, so a feed page (only a handful of game slots)
    covers as many engines as possible and successive feeds surface every enabled game."""
    by_engine: dict[str, list[T]] = {}
    for g in games:
        by_engine.setdefault(engine_of(g) or "", []).append(g)
    queues = list(by_engine.values())
    for q in queues:
        rng.shuffle(q)
    rng.shuffle(queues)
    out: list[T] = []
    while any(queues):
        for q in queues:
            if q:
                out.append(q.pop())
    return out


def moment_score(
    *,
    now: datetime,
    starts_at: datetime | None,
    in_active_window: bool,
    interest_match: bool,
    prompt_len: int = 0,
) -> float:
    score = 0.0
    if in_active_window:
        score += 1000
    if interest_match:
        score += 100
    if starts_at:
        age = (now - starts_at).total_seconds()
        score += max(0, 50 - age / 3600)
    # Prefer mobile-readable prompts so long copy does not crowd answer rows.
    if prompt_len:
        if prompt_len <= 60:
            score += 8
        elif prompt_len <= 90:
            score += 3
        else:
            score -= 12
    return score
