"""Daily -> 4H -> 1H state derivation. Pure functions: given candle history
up to "now" plus resolved config, derive the current pipeline stage fresh
-- no mutation of a saved state machine. Safe to call from the live
scheduler, tests, or a future backtester.

Design notes on Step 2 (4H validation -- see spec):

Once a 4H key level breaks (the anchor), its own fate resolves to exactly
one of three outcomes, checked in this order on every candle from the
breakout onward:

  - Full invalidation: price sweeps (wick or body, doesn't matter how
    that candle's body ultimately closes) past the anchor's own far edge
    -- zone_low for a BUY anchor (RBS), zone_high for a SELL one (SBR);
    the same check `detect_invalidation` uses for QMR. This is checked
    FIRST, unconditionally, ahead of anything else that candle might
    otherwise indicate -- a wick that already swept past can never be
    overridden by that same candle's body closing back "correctly."
    Full invalidation kills the anchor's structure AND the whole day's
    bias for the pair -- see `DayKilled` and `resolve_h4_validation`.
  - "Original": the anchor mitigates its own zone, then a body closes
    back on the continuing/correct side of its alignment_price, without
    ever having closed on the wrong side first. A clean, immediate
    rejection -- unchanged from before this stage's correction.
  - The "in-zone" trigger (previously mislabeled and built as Rule A's
    own trigger): a body closes back through alignment_price without
    ever sweeping past the far edge -- the exact same body-close
    mechanism `detect_break` already uses, just correctly understood now
    as "still ambiguous," not "re-broken, search anywhere." From this
    point, two things race for whichever confirms first: the anchor's
    own eventual recovery (a later body-close back on the correct side),
    or a *nested* POI -- any matching-direction structure whose own
    alignment_price sits between the level and the far edge, regardless
    of when it formed -- rejecting off its own level. See
    `H4Resolution.path`: "in_zone_recovered" vs. "in_zone_nested".

Rule C: if the anchor's own path above never resolves at all (price just
keeps running, never mitigating or sweeping), a BROAD search -- any
matching-direction POI further along, not zone-nested -- races against
whatever the anchor's own path resolved to; if Rule C's candidate
confirms earlier, it wins outright regardless of whether the anchor was
otherwise heading toward "original" or the in-zone race. A Rule C
candidate DOES have a formation-time floor, though: it must be formed at
or after `daily_rejection_h4_index` (see `_candidate_pois_beyond`'s own
`floor_index` param, which every real caller here passes) -- a candidate
formed before the daily rejection extreme was never a real alternative
to the anchor to begin with, it just happens to sit nearby in price.
Bounded, like everything else here, to end before any full invalidation
-- day-kill is never itself a trigger for a broader search, it's simply
the point past which nothing else can resolve any more (see
`resolve_h4_validation`'s own module notes on why day-kill only ever
propagates from whichever structure is actually being tracked, not from
every Rule B candidate that was merely considered).

Rule B (a newer, independent 4H rejection forms while still waiting for
the 1H breakout of an older one): handled one level up, in
`resolve_h4_validation`, by re-trying the whole per-anchor resolution
above against every later-forming matching key level and preferring
whichever fully resolved most recently.

Enabled-POI-types filtering: every search below takes an `enabled_types`
set (resolved by the caller from GET /api/internal/config's
enabled_daily_pois / enabled_4h_pois, override-else-default -- never
hardcoded here). A disabled type is never generated as a candidate in
the first place, raw or flipped -- see `_all_raw_pois` and
`_candidate_pois_beyond`.
"""
from __future__ import annotations

from typing import FrozenSet, List, Optional, Sequence, Tuple, Union

from datetime import datetime

from .entry import derive_h1_entry, has_h1_breakout
from .indicators import atr_series
from .models import (
    FLIPPED_TYPE,
    BreakEvent,
    Candle,
    DailyBiasResult,
    DayKilled,
    Direction,
    EmittedSignalInfo,
    H4Resolution,
    LockedStructureRef,
    MultiCycleState,
    PairConfig,
    PairCycleState,
    PairState,
    POI,
    POITolerance,
    POIType,
    ReasoningTrail,
    RejectionEvent,
    SignalDraft,
    Stage,
    Timeframe,
    TrackedCycle,
)
from .poi_detection import (
    detect_break,
    detect_ocls,
    detect_resistance_key_levels,
    detect_support_key_levels,
    find_latest_rejection,
    find_rejection,
    flip_poi_after_break,
    mitigation_bounds,
)
from .reset import compute_expiry_time
from .time_utils import first_index_at_or_after


def _all_raw_pois(
    candles: Sequence[Candle], atr: Sequence[Optional[float]], tolerance: POITolerance,
    timeframe: Timeframe, enabled_types: FrozenSet[POIType],
) -> List[POI]:
    """Only ever detects the 3 raw types that are actually enabled --
    a disabled type is never even searched for, let alone returned."""
    pois: List[POI] = []
    if POIType.OCL in enabled_types:
        pois += detect_ocls(candles, atr, tolerance, timeframe)
    if POIType.RESISTANCE_KEY_LEVEL in enabled_types:
        pois += detect_resistance_key_levels(candles, atr, tolerance, timeframe)
    if POIType.SUPPORT_KEY_LEVEL in enabled_types:
        pois += detect_support_key_levels(candles, atr, tolerance, timeframe)
    return pois


def derive_daily_bias(
    d1_candles: Sequence[Candle],
    tolerance: POITolerance,
    lookback_candles: int,
    enabled_daily_pois: FrozenSet[POIType],
) -> Optional[DailyBiasResult]:
    """Step 1: whichever eligible POI produces a valid rejection on
    TODAY's candle specifically -- the last one in d1_candles -- never a
    rejection that already confirmed on an earlier day, even if no other
    candidate exists. If today's candle doesn't produce one, there is no
    bias for tomorrow on this pair; this never falls back into the
    lookback window for an older confirmed rejection. The POI being
    rejected FROM can still be old (anywhere in the lookback window) --
    only the rejection's own confirmation is pinned to today.

    Bias direction inherently restricts which of the 6 POI types are
    even considered -- a bearish bias only ever looks at bearish OCL,
    inverse-of-bullish-OCL, SBR, and resistance key level (never their
    bullish-only counterparts); a bullish bias mirrors this. This falls
    out for free from running `_direction_matching_pois` once per
    direction: a SELL search can structurally never produce a
    BUY-facing raw POI or a BUY-facing flip, so enabled_daily_pois can
    only ever further restrict within whichever 4 types that direction
    already limits itself to -- never re-admit the other 2.

    A POI is never "used up" by an earlier rejection: `find_latest_rejection`
    re-arms after every confirmed cycle, so the exact same POI rejecting
    again today, independently of some earlier day's rejection, is just
    as valid as a brand new POI would be. When more than one candidate
    (in either direction) validly rejects today, the most recently
    formed one wins -- the same "nearest wins" convention used
    everywhere else in this pipeline (see e.g. find_h1_key_level_before).
    """
    atr = atr_series(d1_candles, period=14)
    today_index = len(d1_candles) - 1
    # lookback_candles is a plain integer candle count (see
    # PairConfig.poi_lookback_candles), not a percentage -- used directly
    # as a slice boundary.
    cutoff = max(0, len(d1_candles) - lookback_candles)

    best: Optional[DailyBiasResult] = None
    for needed_direction in (Direction.SELL, Direction.BUY):
        candidates = _direction_matching_pois(
            d1_candles, atr, tolerance, Timeframe.D1, needed_direction, cutoff, enabled_daily_pois,
            bound_flipped_types=True,
        )
        for poi, invalidated_at in candidates:
            search_start = poi.formed_index + 1
            if search_start > today_index:
                continue
            search_end = invalidated_at if invalidated_at is not None else len(d1_candles)
            rejection = find_latest_rejection(
                poi.alignment_price, poi.direction, *mitigation_bounds(poi),
                d1_candles[search_start:search_end], search_start,
            )
            if rejection is None or rejection.confirmation_index != today_index:
                continue
            if best is None or poi.formed_index > best.poi.formed_index:
                best = DailyBiasResult(poi=poi, rejection=rejection)
    return best


def _matching_key_levels(
    candles: Sequence[Candle], atr: Sequence[Optional[float]], tolerance: POITolerance,
    timeframe: Timeframe, daily_bias_direction: Direction, enabled_types: FrozenSet[POIType],
) -> List[POI]:
    """Resistance levels validate a BUY bias (break up -> RBS); support
    levels validate a SELL bias (break down -> SBR).

    Both the raw type AND the type it would flip into must be enabled --
    this is intentional, not a bug: RBS/SBR/Inverse OCL aren't independent
    patterns, they're just the *name* for what a resistance/support/OCL
    POI becomes once broken. Disabling the raw type means the pattern is
    never even detected; disabling the flip type means we'd detect it but
    must never treat its breakout as a valid confirming structure. Either
    one being off breaks the whole pathway, so both must be on for it to
    produce anything.

    TODO(admin-ui): when the pair-settings UI for enabled_daily_pois /
    enabled_4h_pois gets built, surface this coupling explicitly (e.g. a
    tooltip on the RBS toggle: "requires Resistance Key Level") so an
    admin who enables RBS alone isn't silently left with a toggle that
    can never fire.
    """
    if daily_bias_direction == Direction.BUY:
        raw_type, flip_type = POIType.RESISTANCE_KEY_LEVEL, POIType.RBS
    else:
        raw_type, flip_type = POIType.SUPPORT_KEY_LEVEL, POIType.SBR

    if raw_type not in enabled_types or flip_type not in enabled_types:
        return []
    if raw_type == POIType.RESISTANCE_KEY_LEVEL:
        return detect_resistance_key_levels(candles, atr, tolerance, timeframe)
    return detect_support_key_levels(candles, atr, tolerance, timeframe)


def _invalidation_bound(poi: POI, candles: Sequence[Candle]) -> Optional[int]:
    """The index (exclusive) beyond which this raw POI's own direction is
    no longer a legitimate rejection candidate -- the first later candle
    whose body closes on the OPPOSITE side of `poi.alignment_price`. This
    is the exact same trigger `detect_break` uses to flip a raw POI into
    its own RBS/SBR/Inverse OCL counterpart (ANY opposite-direction
    body-close, no magnitude or zone-edge threshold -- unlike RBS/SBR's
    later, separate sweep-based `detect_invalidation`). None if no such
    close exists yet.

    Applies uniformly to every raw POI type -- OCL, RESISTANCE_KEY_LEVEL,
    SUPPORT_KEY_LEVEL alike. A raw level and its flipped counterpart are
    mutually exclusive structurally: once a genuine body-close break
    fires, the level has already become RBS/SBR/Inverse OCL system-wide
    (that's the exact same mechanism the opposite-direction branch of
    `_direction_matching_pois` uses to build that flipped candidate), so
    it cannot simultaneously still be watched in its original raw
    direction too. This was previously scoped to OCL only, on the theory
    that key levels' lack of an "Inverse" concept meant they should never
    be bounded at all -- that didn't survive contact with real data (see
    the Volatility 75 Index 2026-06-18 case: a resistance key level broke
    upward on 06-16, yet was still treated as eligible for a SELL
    rejection three days later, producing a bias that directly
    contradicted its own already-flipped RBS reading, which had no valid
    rejection of its own).

    A mere wick touch or same-candle wrong-side close that never actually
    produces a body-close beyond alignment_price does NOT invalidate --
    no magnitude/zone-edge threshold beyond detect_break's own rule (see
    test_daily_bias_allows_a_second_independent_mitigation_when_no_break_ever_occurred
    for the boundary this preserves: repeated legitimate retests of a
    level that never actually broke must stay valid, unbounded, exactly
    as before).

    Also applied to an already-flipped POI (RBS/SBR/Inverse OCL) at the
    Daily stage specifically -- see `_direction_matching_pois`'s
    `bound_flipped_types` param. Once an RBS/SBR forms, a body-close back
    through its own level in the ORIGINAL (pre-break) direction kills it
    permanently too, at Daily; a raw POI and its own flipped counterpart
    share the same "one genuine wrong-direction close ends this
    structure" rule there. `detect_break`'s direction-branch logic is
    identical either way (it only looks at `poi.direction`/
    `poi.alignment_price`, never `poi.type`), so no separate
    implementation is needed for the flipped case -- see the Volatility
    75 Index 2026-06-15 case: an RBS (origin resistance formed 2026-05-05,
    broken 2026-06-12/13) gets its first post-break candle body-close
    back below its own alignment_price on 06-15 -- this must kill the RBS
    right there, before it can wrongly "confirm" a BUY rejection off it
    two days later.

    At H4, flipped types are NEVER bounded by this (bound_flipped_types
    defaults to False, and H4's own callers never override it) -- Rule
    B's "a POI is never used up" repeat-rejection depends on this staying
    unbounded there; only the Daily stage got this stricter rule."""
    if poi.formed_index + 1 >= len(candles):
        return None
    break_event = detect_break(poi, candles[poi.formed_index + 1:], poi.formed_index + 1)
    return break_event.break_index if break_event is not None else None


def _direction_matching_pois(
    candles: Sequence[Candle],
    atr: Sequence[Optional[float]],
    tolerance: POITolerance,
    timeframe: Timeframe,
    needed_direction: Direction,
    floor_index: int,
    enabled_types: FrozenSet[POIType],
    exclude: Optional[POI] = None,
    bound_flipped_types: bool = False,
) -> List[Tuple[POI, Optional[int]]]:
    """The core "raw + flip, direction-matched" search shared by Stage 1's
    Daily-bias candidate gathering and Stage 2's Rule A/C pool. Every POI
    -- of any of the 6 types, subject to `enabled_types` -- formed at or
    after `floor_index` is eligible if either:

      - its OWN direction already matches `needed_direction` (no break
        needed -- a raw OCL/resistance/support POI, or an already-flipped
        one, watched directly); or
      - it's a raw POI of the OPPOSITE base direction that goes on to
        break (RBS/SBR/Inverse OCL) with its post-break direction landing
        on `needed_direction`.

    For the second case, both the raw type and its flipped type must be
    enabled (same raw+flip coupling as `_matching_key_levels`, see its
    docstring for why) -- a disabled RBS, say, means a broken resistance
    level is never treated as a valid candidate here, even if resistance
    levels themselves are enabled.

    Each candidate is returned paired with an invalidation bound (None,
    or an index its own rejection search must end before) -- see
    `_invalidation_bound`'s own docstring: this fires for any same-
    direction raw POI (OCL, RESISTANCE_KEY_LEVEL, SUPPORT_KEY_LEVEL
    alike) once a genuine body-close break flips it into its own
    RBS/SBR/Inverse OCL counterpart. Every caller MUST bound its own
    rejection search to end at this index when it's not None -- this is
    what closes the gap that let a bullish OCL, already broken into a
    bearish Inverse OCL by an intervening body-close, still "confirm" a
    same-direction (bullish) rejection days later -- and, identically,
    what closes the same gap for a resistance/support key level already
    broken into RBS/SBR.

    `bound_flipped_types` (Daily-stage only -- see `derive_daily_bias`'s
    own call, the only caller that passes True): once an RBS/SBR/Inverse
    OCL forms, ANY later body-close back through its own alignment_price
    in the opposite direction -- even one that doesn't itself look like a
    same-direction rejection attempt, e.g. a "not yet confirmed" close
    while still waiting to mitigate -- kills that structure permanently
    at the Daily timeframe. This is deliberately NOT the default and
    deliberately NOT applied at H4: `_resolve_from_key_level`'s own
    anchor resolution never routes through this function at all (its
    rejection search always goes through `find_rejection`/
    `mitigation_bounds` directly, unbounded except by full invalidation),
    and both of H4's OWN callers here (`_candidate_pois_beyond` for Rule
    C, and the nested-candidate call inside `_resolve_from_key_level`)
    leave this at its default False -- H4's Rule B "a POI is never used
    up" repeat-rejection behavior depends on flipped types staying
    unbounded there, and stays exactly as before."""
    candidates: List[Tuple[POI, Optional[int]]] = []
    raw = _all_raw_pois(candles, atr, tolerance, timeframe, enabled_types)

    for poi in raw:
        if poi.formed_index < floor_index:
            continue
        if exclude is not None and poi.type == exclude.type and poi.formed_index == exclude.formed_index:
            continue

        if poi.direction == needed_direction:
            candidates.append((poi, _invalidation_bound(poi, candles)))
            continue

        if poi.direction == needed_direction.opposite and FLIPPED_TYPE[poi.type] in enabled_types:
            if poi.formed_index + 1 >= len(candles):
                continue
            break_event = detect_break(poi, candles[poi.formed_index + 1:], poi.formed_index + 1)
            if break_event is not None:
                flipped = flip_poi_after_break(break_event)
                bound = _invalidation_bound(flipped, candles) if bound_flipped_types else None
                candidates.append((flipped, bound))

    return candidates


def _candidate_pois_beyond(
    h4_candles: Sequence[Candle],
    atr_h4: Sequence[Optional[float]],
    tolerance: POITolerance,
    needed_direction: Direction,
    after_index: int,
    enabled_types: FrozenSet[POIType],
    floor_index: int = 0,
    exclude: Optional[POI] = None,
) -> List[Tuple[POI, int, Optional[int]]]:
    """The shared Rule A/C candidate pool -- see `_direction_matching_pois`
    for the raw+flip matching itself. Every match is paired with the
    LATER of (a) `after_index` (the anchor's own breakout) and (b) the
    index the candidate itself became ready to watch, AND with
    `_direction_matching_pois`'s own invalidation bound (None, or the
    index its rejection search must end before -- see that function's
    docstring; every caller here must respect it the same way). A
    flipped candidate's `formed_index` is already its break index (see
    `flip_poi_after_break`), so `poi.formed_index + 1` alone covers both
    the already-facing-the-right-way case and the broke-into-alignment
    case -- one formula, not two.

    `floor_index` bounds candidate ELIGIBILITY itself (not merely when
    its own rejection search may start) -- a POI formed before this
    point never enters the pool at all, regardless of how recently its
    own rejection might otherwise confirm. This defaults to 0 (no
    floor) only for callers that haven't been updated to pass one; every
    real caller in this module passes `daily_rejection_h4_index`, since
    Rule A/C candidates are explanations for why the ANCHOR (a
    structure that, by definition, formed before the daily rejection)
    lost the race to something that exists BECAUSE of that rejection --
    not to some unrelated, older structure that merely happens to sit
    near the anchor's own break candle and get swept through
    coincidentally. A candidate formed before the daily rejection
    extreme was never a real alternative to begin with.
    """
    matched = _direction_matching_pois(
        h4_candles, atr_h4, tolerance, Timeframe.H4, needed_direction, floor_index, enabled_types, exclude,
    )
    return [(poi, max(poi.formed_index + 1, after_index + 1), invalidated_at) for poi, invalidated_at in matched]


def _original_rejection_race(
    h4_candles: Sequence[Candle],
    atr_h4: Sequence[Optional[float]],
    tolerance: POITolerance,
    needed_direction: Direction,
    after_index: int,
    formation_floor_index: int,
    enabled_types: FrozenSet[POIType],
    exclude: Optional[POI] = None,
) -> List[Tuple[POI, RejectionEvent]]:
    """Every clean, immediate ORIGINAL rejection (mitigate, then a body
    close back on the correct side -- no in-zone racing, no nested
    candidates, no recovery mechanic) among the same full 6-type,
    4-per-direction pool `_candidate_pois_beyond` already builds for
    cycle 1's own Rule C -- reused here for the two other places that
    same rule now applies: the repeated-Rule-C discovery chain (every
    cycle after the first) and Rule B's own racing pool. Callers pick
    whichever result confirms EARLIEST (chain discovery, cycle 1's own
    Rule C) or LATEST (Rule B) from what's returned here -- this function
    itself has no preference.

    `after_index` is the confirmation-time floor -- cycle 1's own
    anchor's break (Rule C, unchanged), or the previous cycle's own
    confirmation candle (the chain / Rule B). `formation_floor_index`
    (daily_rejection_h4_index) is the ONE fixed formation-time floor,
    identical across every use -- a candidate's own formation can
    predate whatever structure came before it (real example: the
    Volatility 75 Index 2026-06-04 case, where the winning OCL formed
    before the RBS anchor's own breakout); only CONFIRMATION time is
    ever chained forward between cycles, via `after_index`.

    No far-edge/day-kill bound applied here -- the one caller that needs
    one (cycle 1's own Rule C, inside `_resolve_from_key_level`) already
    truncates `h4_candles` itself before calling `_candidate_pois_beyond`
    directly; every other caller (chain discovery, Rule B) passes
    `h4_candles` untruncated, since full invalidation only ever applies
    to cycle 1's own anchor, never to anything discovered here."""
    candidates = _candidate_pois_beyond(
        h4_candles, atr_h4, tolerance, needed_direction, after_index=after_index,
        enabled_types=enabled_types, floor_index=formation_floor_index, exclude=exclude,
    )
    results: List[Tuple[POI, RejectionEvent]] = []
    for candidate, search_start, invalidated_at in candidates:
        effective_end = min(len(h4_candles), invalidated_at) if invalidated_at is not None else len(h4_candles)
        if search_start >= effective_end:
            continue
        rejection = find_rejection(
            candidate.alignment_price, candidate.direction, *mitigation_bounds(candidate),
            h4_candles[search_start:effective_end], search_start,
        )
        if rejection is not None:
            results.append((candidate, rejection))
    return results


def _reconstruct_break_event(candidate: POI, h4_candles: Sequence[Candle]) -> Optional[BreakEvent]:
    """None for a raw, never-broken candidate (an OCL/resistance/support
    level that confirmed directly, no breakout involved). For an
    already-flipped candidate (Inverse OCL/RBS/SBR), re-derives the exact
    break event that created it, from `candidate.origin` (the pre-flip
    raw POI `flip_poi_after_break` always sets) -- cheap and
    deterministic (the same break `detect_break` already found once),
    called at most once per resolved cycle, never inside a race loop."""
    if candidate.origin is None:
        return None
    return detect_break(candidate.origin, h4_candles[candidate.origin.formed_index + 1:], candidate.origin.formed_index + 1)


def _find_full_invalidation_index(
    anchor: POI, candles_after: Sequence[Candle], start_index: int,
) -> Optional[int]:
    """The first candle -- wick or body, doesn't matter how it ultimately
    closes -- that sweeps past the anchor's own far edge: zone_low for a
    BUY-direction anchor (RBS), zone_high for a SELL-direction one
    (SBR). Same check `detect_invalidation` uses for QMR; here it means
    the anchor's structure, and the whole day's bias for this pair, is
    dead."""
    for offset, c in enumerate(candles_after):
        if anchor.direction == Direction.BUY:
            if c.low <= anchor.zone_low:
                return start_index + offset
        else:
            if c.high >= anchor.zone_high:
                return start_index + offset
    return None


def _resolve_from_key_level(
    key_level: POI,
    h4_candles: Sequence[Candle],
    atr_h4: Sequence[Optional[float]],
    tolerance: POITolerance,
    daily_bias_direction: Direction,
    enabled_types: FrozenSet[POIType],
    daily_rejection_h4_index: int,
) -> Union[H4Resolution, DayKilled, None]:
    break_event = detect_break(key_level, h4_candles[key_level.formed_index + 1:], key_level.formed_index + 1)
    if break_event is None:
        return None

    anchor = flip_poi_after_break(break_event)
    scan_start = break_event.break_index + 1

    # Full invalidation is checked first, unconditionally -- a sweep
    # past the anchor's far edge kills the day regardless of where any
    # candle's body (including the sweeping candle's own) ends up
    # closing. Everything below is bounded to end before it.
    day_kill_index = _find_full_invalidation_index(anchor, h4_candles[scan_start:], scan_start)
    search_end = day_kill_index if day_kill_index is not None else len(h4_candles)
    bounded = h4_candles[scan_start:search_end]

    # "Original": mitigates the anchor's own zone, then a body closes
    # back on the continuing/correct side of alignment_price.
    original_rejection = find_rejection(
        anchor.alignment_price, anchor.direction, *mitigation_bounds(anchor),
        bounded, scan_start,
    )
    # The corrected "in-zone" trigger -- a body closes back through
    # alignment_price without ever sweeping past the far edge. Same
    # detect_break mechanism previously mislabeled as Rule A's own
    # trigger.
    in_zone_trigger = detect_break(anchor, bounded, scan_start)

    anchor_rejection, anchor_path, anchor_active_poi = None, None, anchor

    if original_rejection is not None and (
        in_zone_trigger is None or original_rejection.confirmation_index < in_zone_trigger.break_index
    ):
        anchor_rejection, anchor_path = original_rejection, "original"
    elif in_zone_trigger is not None:
        # Race: the anchor's own eventual recovery vs. a nested POI --
        # any matching-direction structure whose own alignment_price
        # sits between the level and the far edge, regardless of when it
        # formed -- whichever confirms first wins.
        recovery_start = in_zone_trigger.break_index + 1
        anchor_recovery = find_rejection(
            anchor.alignment_price, anchor.direction, *mitigation_bounds(anchor),
            h4_candles[recovery_start:search_end], recovery_start,
        )

        far_edge = anchor.zone_low if anchor.direction == Direction.BUY else anchor.zone_high
        zone_lo, zone_hi = sorted((anchor.alignment_price, far_edge))
        # `_candidate_pois_beyond`, not raw `_direction_matching_pois` --
        # this is what makes the returned search_start correctly clamp to
        # max(candidate.formed_index + 1, scan_start), the exact fix for
        # the Volatility 75 Index 2026-06-04 cycle-3 bug: a manually
        # recomputed `candidate.formed_index + 1` here (the old code)
        # could reach BEFORE this anchor's own break, wrongly crediting a
        # rejection that confirmed before the anchor even broke.
        nested_candidates = [
            (p, search_start, invalidated_at) for p, search_start, invalidated_at in _candidate_pois_beyond(
                h4_candles, atr_h4, tolerance, daily_bias_direction, after_index=scan_start - 1,
                enabled_types=enabled_types, floor_index=daily_rejection_h4_index, exclude=key_level,
            )
            if zone_lo <= p.alignment_price <= zone_hi
        ]
        nested_rejection, nested_poi = None, None
        for candidate, candidate_start, invalidated_at in sorted(nested_candidates, key=lambda triple: triple[0].formed_index):
            effective_end = min(search_end, invalidated_at) if invalidated_at is not None else search_end
            if candidate_start >= effective_end:
                continue
            rejection = find_rejection(
                candidate.alignment_price, candidate.direction, *mitigation_bounds(candidate),
                h4_candles[candidate_start:effective_end], candidate_start,
            )
            if rejection is not None and (nested_rejection is None or rejection.confirmation_index < nested_rejection.confirmation_index):
                nested_rejection, nested_poi = rejection, candidate

        if anchor_recovery is not None and (
            nested_rejection is None or anchor_recovery.confirmation_index <= nested_rejection.confirmation_index
        ):
            anchor_rejection, anchor_path = anchor_recovery, "in_zone_recovered"
        elif nested_rejection is not None:
            anchor_rejection, anchor_path, anchor_active_poi = nested_rejection, "in_zone_nested", nested_poi

    # Rule C: broad, not zone-nested -- any matching-direction POI
    # further along, regardless of when it formed. Races against
    # whatever the anchor's own path above resolved to (or lack
    # thereof); bounded the same way, to end before any full
    # invalidation. Scans EVERY eligible candidate and keeps whichever
    # one's rejection confirms EARLIEST -- not merely the first one
    # encountered in formed_index order that has any eventual rejection
    # at all, which could be an old, practically unrelated structure
    # that just happens to sit early in the sort and resolve months
    # later, while a far more relevant, later-forming candidate that
    # resolves within days never gets checked because the loop already
    # broke. Same "keep the earliest confirmation, don't stop early"
    # pattern as the in-zone nested race immediately above.
    rule_c_candidates = sorted(
        _candidate_pois_beyond(
            h4_candles, atr_h4, tolerance, daily_bias_direction, break_event.break_index,
            enabled_types, floor_index=daily_rejection_h4_index, exclude=key_level,
        ),
        key=lambda pair: pair[0].formed_index,
    )
    rule_c_rejection, rule_c_poi = None, None
    for candidate, search_start, invalidated_at in rule_c_candidates:
        effective_end = min(search_end, invalidated_at) if invalidated_at is not None else search_end
        if search_start >= effective_end:
            continue
        rejection = find_rejection(
            candidate.alignment_price, candidate.direction, *mitigation_bounds(candidate),
            h4_candles[search_start:effective_end], search_start,
        )
        if rejection is not None and (rule_c_rejection is None or rejection.confirmation_index < rule_c_rejection.confirmation_index):
            rule_c_rejection, rule_c_poi = rejection, candidate

    if anchor_rejection is not None and (
        rule_c_rejection is None or anchor_rejection.confirmation_index <= rule_c_rejection.confirmation_index
    ):
        return H4Resolution(
            key_level=key_level, break_event=break_event, active_poi=anchor_active_poi,
            rejection=anchor_rejection, path=anchor_path,
        )
    if rule_c_rejection is not None:
        return H4Resolution(
            key_level=key_level, break_event=break_event, active_poi=rule_c_poi,
            rejection=rule_c_rejection, path="rule_c_shifted",
        )
    if day_kill_index is not None:
        return DayKilled(
            key_level=key_level, invalidated_at=h4_candles[day_kill_index].time, invalidated_index=day_kill_index,
        )
    return None


def _find_base_key_level(
    h4_candles: Sequence[Candle],
    atr_h4: Sequence[Optional[float]],
    tolerance: POITolerance,
    daily_bias_direction: Direction,
    daily_rejection_h4_index: int,
    enabled_4h_pois: FrozenSet[POIType],
) -> Optional[POI]:
    """Cycle 1's own anchor: the last matching-type (resistance/support
    key level) raw POI formed before the daily rejection's own reversal
    point. Shared by `_discover_h4_chain`, `_is_base_anchor`, and
    `derive_pair_state`'s own single-cycle convenience path (used when no
    explicit `key_level` is given -- direct callers/tests, not
    `derive_pair_cycles`, which always resolves and passes an explicit
    one)."""
    raw_levels = _matching_key_levels(h4_candles, atr_h4, tolerance, Timeframe.H4, daily_bias_direction, enabled_4h_pois)
    prior = [p for p in raw_levels if p.formed_index < daily_rejection_h4_index]
    if not prior:
        return None
    return max(prior, key=lambda p: p.formed_index)


def _is_base_anchor(
    key_level: POI,
    h4_candles: Sequence[Candle],
    atr_h4: Sequence[Optional[float]],
    tolerance: POITolerance,
    daily_bias_direction: Direction,
    daily_rejection_h4_index: int,
    enabled_4h_pois: FrozenSet[POIType],
) -> bool:
    """Whether `key_level` is cycle 1 -- the base anchor, the only cycle
    that ever gets the full original/in-zone-recovered/in-zone-nested
    lifecycle (see `_resolve_from_key_level`). Every cycle after the
    first, discovered via the repeated-Rule-C chain, gets the simpler
    original-only resolution instead (`_resolve_chain_candidate`). Only
    RESISTANCE_KEY_LEVEL/SUPPORT_KEY_LEVEL can ever BE the base anchor
    (unchanged -- `_matching_key_levels`'s own role), so anything else is
    immediately, cheaply ruled out."""
    if key_level.type not in (POIType.RESISTANCE_KEY_LEVEL, POIType.SUPPORT_KEY_LEVEL):
        return False
    base = _find_base_key_level(h4_candles, atr_h4, tolerance, daily_bias_direction, daily_rejection_h4_index, enabled_4h_pois)
    return base is not None and base.type == key_level.type and base.formed_at == key_level.formed_at


def _resolve_chain_candidate(key_level: POI, h4_candles: Sequence[Candle]) -> Optional[H4Resolution]:
    """Cycle 2+'s own natural, deterministic resolution: a single, direct
    original-rejection check off this exact, already-identified
    candidate (via `find_poi_by_identity`) -- no in-zone racing, no
    nested candidates, no recovery mechanic, and unbounded (no day-kill
    applies past cycle 1's own anchor, confirmed this session)."""
    search_start = key_level.formed_index + 1
    if search_start >= len(h4_candles):
        return None
    rejection = find_rejection(
        key_level.alignment_price, key_level.direction, *mitigation_bounds(key_level),
        h4_candles[search_start:], search_start,
    )
    if rejection is None:
        return None
    return H4Resolution(
        key_level=key_level, break_event=_reconstruct_break_event(key_level, h4_candles),
        active_poi=key_level, rejection=rejection, path="rule_c_shifted",
    )


def _race_for_slot(
    base: H4Resolution,
    is_base_anchor: bool,
    h4_candles: Sequence[Candle],
    atr_h4: Sequence[Optional[float]],
    tolerance: POITolerance,
    daily_bias_direction: Direction,
    daily_rejection_h4_index: int,
    enabled_4h_pois: FrozenSet[POIType],
) -> H4Resolution:
    """Rule B: while this slot hasn't yet taken its own 1H entry, race
    for whichever confirms most recently -- (a) the exact same POI
    producing a second, independent, later original rejection
    (`find_latest_rejection` re-arms after every confirmed cycle, so a
    POI is never "used up"), or (b) a genuinely different, newer,
    direction-matching candidate from the full 6-type pool producing its
    own clean original rejection. Whichever confirms latest wins,
    superseding whatever `base` currently is. Applies identically
    whether `base` is cycle 1's own anchor or a chain-discovered later
    cycle -- the only difference is the same-POI repeat's own day-kill
    bound, which only ever applies to cycle 1's own anchor."""
    best = base

    repeat_start = best.rejection.confirmation_index + 1
    if repeat_start < len(h4_candles):
        if is_base_anchor:
            repeat_day_kill = _find_full_invalidation_index(best.active_poi, h4_candles[repeat_start:], repeat_start)
            repeat_end = repeat_day_kill if repeat_day_kill is not None else len(h4_candles)
        else:
            repeat_end = len(h4_candles)
        if repeat_start < repeat_end:
            repeat = find_latest_rejection(
                best.active_poi.alignment_price, best.active_poi.direction,
                *mitigation_bounds(best.active_poi), h4_candles[repeat_start:repeat_end], repeat_start,
            )
            if repeat is not None and repeat.confirmation_index > best.rejection.confirmation_index:
                best = H4Resolution(
                    key_level=best.key_level, break_event=best.break_event, active_poi=best.active_poi,
                    rejection=repeat, path="rule_b_shifted",
                )

    pool = _original_rejection_race(
        h4_candles, atr_h4, tolerance, daily_bias_direction, after_index=base.rejection.confirmation_index,
        formation_floor_index=daily_rejection_h4_index, enabled_types=enabled_4h_pois, exclude=base.active_poi,
    )
    if pool:
        newer_candidate, newer_rejection = max(pool, key=lambda pair: pair[1].confirmation_index)
        if newer_rejection.confirmation_index > best.rejection.confirmation_index:
            best = H4Resolution(
                # key_level=best.key_level, NOT newer_candidate -- this
                # slot's own key_level identifies WHICH TRACKED SLOT this
                # is (cycle 1's own raw pre-break anchor, or a chain
                # cycle's own identity), a stable fact that must survive
                # Rule B superseding active_poi to a genuinely different
                # candidate, exactly like the same-POI-repeat branch
                # above already preserves it. A prior version of this
                # branch collapsed key_level to the newer candidate
                # instead, silently losing the slot's own original
                # identity from `reasoning.h4_breakout_level` the moment
                # a different candidate won Rule B -- the ONLY case that
                # ever mattered for, since a same-POI repeat never
                # changes it and a chain cycle's own natural resolution
                # already has key_level==active_poi trivially.
                key_level=best.key_level, break_event=_reconstruct_break_event(newer_candidate, h4_candles),
                active_poi=newer_candidate, rejection=newer_rejection, path="rule_b_shifted",
            )
    return best


def build_locked_structure_ref(resolution: H4Resolution) -> LockedStructureRef:
    """Captures the EXACT structure a just-dispatched signal was derived
    from, for `EmittedSignalInfo.locked_structure` -- see that field's
    own docstring for why this (identity + rejection reconstruction), not
    a re-derivable timestamp, is what keeps `resolve_h4_validation`'s own
    freeze genuinely deterministic. Shared by every real dispatch site
    (`backtest.simulator`, `scheduler`) so they build this identically."""
    return LockedStructureRef(
        active_poi_type=resolution.active_poi.type,
        active_poi_formed_at=resolution.active_poi.formed_at,
        active_poi_path=resolution.path,
        rejection_confirmed_at=resolution.rejection.confirmation_candle.time,
    )


def _reconstruct_locked_resolution(
    h4_candles: Sequence[Candle],
    tolerance: POITolerance,
    key_level: POI,
    locked_structure: LockedStructureRef,
    enabled_4h_pois: FrozenSet[POIType],
) -> Optional[H4Resolution]:
    """Deterministically rebuilds the EXACT `H4Resolution` that actually
    produced a now-locked signal, from its own persisted
    `LockedStructureRef` -- see that dataclass's own docstring for why
    this (identity + rejection reconstruction) replaces the earlier
    approach (re-truncating h4_candles to a timestamp and re-racing),
    which turned out to be structurally unable to guarantee determinism.

    `active_poi` is re-located via `find_poi_by_identity` -- a stable,
    monotonic fact, unaffected by how much more h4 data has since
    arrived. Its own rejection is then reconstructed via
    `find_latest_rejection`, bounded to end EXACTLY at
    `rejection_confirmed_at`'s own candle: bounding the upper edge this
    tightly forces the search to land on that specific mitigate+confirm
    cycle regardless of whether the ORIGINAL winning search used "first"
    semantics (Rule C / a chain link's own natural resolution) or
    "latest" semantics (Rule B's same-POI-repeat) -- in the "first" case
    there is nothing else in the bounded window to find instead; in the
    "latest" case, using "latest" here directly reproduces the same
    selection. The floor is always `active_poi.formed_index + 1`
    (broader than a same-POI repeat's own true floor would be, but
    harmless -- see the confirmation_index equality check below, which
    would fail/return None if this ever picked up a different rejection
    instead).

    `key_level` (the caller's own, already re-located tracked-slot
    identity -- NOT re-derived from `locked_structure`) is used for the
    returned `H4Resolution.key_level` UNCONDITIONALLY, even when it
    differs from the reconstructed `active_poi` -- e.g. cycle 1's own
    raw pre-break anchor stays reportable via `key_level` even once Rule
    B has locked onto a genuinely different candidate as `active_poi`.
    Collapsing key_level to active_poi here (an earlier version of this
    function did) would silently lose that distinction from
    `reasoning.h4_breakout_level` for every locked, Rule-B-superseded
    cycle -- see `_race_for_slot`'s own matching fix and docstring."""
    active_poi = find_poi_by_identity(
        h4_candles, tolerance, locked_structure.active_poi_type, locked_structure.active_poi_formed_at, enabled_4h_pois,
    )
    if active_poi is None:
        return None

    target_index = first_index_at_or_after(h4_candles, locked_structure.rejection_confirmed_at)
    if target_index >= len(h4_candles) or h4_candles[target_index].time != locked_structure.rejection_confirmed_at:
        return None  # the confirming candle isn't visible in this window -- shouldn't happen once locked

    search_start = active_poi.formed_index + 1
    if search_start > target_index:
        return None
    rejection = find_latest_rejection(
        active_poi.alignment_price, active_poi.direction, *mitigation_bounds(active_poi),
        h4_candles[search_start:target_index + 1], search_start,
    )
    if rejection is None or rejection.confirmation_index != target_index:
        return None

    return H4Resolution(
        key_level=key_level, break_event=_reconstruct_break_event(active_poi, h4_candles),
        active_poi=active_poi, rejection=rejection, path=locked_structure.active_poi_path,
    )


def resolve_h4_validation(
    daily_bias_direction: Direction,
    h4_candles: Sequence[Candle],
    tolerance: POITolerance,
    daily_rejection_h4_index: int,
    enabled_4h_pois: FrozenSet[POIType],
    key_level: POI,
    locked_structure: Optional[LockedStructureRef] = None,
) -> Union[H4Resolution, DayKilled, None]:
    """Step 2, per-cycle: resolve THIS SPECIFIC, already-identified
    structure (`key_level` -- reconstructed by the caller via
    `find_poi_by_identity` from a tracked cycle's own persisted
    identity; `derive_pair_cycles` is the only real caller, once per
    tracked cycle, cycle 1 included).

    `locked_structure` (the ledger's own `last_signal_this_reset
    .locked_structure` -- see that dataclass's own docstring; None
    unless a 1H entry has actually been taken off this specific
    structure): while None, Rule B keeps racing for this slot using the
    full `h4_candles` given (see `_race_for_slot`) -- whatever it
    currently finds is free to keep moving forward as more candles
    close. Once set, the reported structure FREEZES, deterministically
    and permanently, to the EXACT structure `locked_structure` names
    (see `_reconstruct_locked_resolution`) -- never re-raced, and never
    silently reverted to the anchor's own un-raced natural resolution
    either (an earlier version of this function did that unconditionally
    once locked, discarding whatever Rule B had actually raced to by
    lock time).

    Whether `key_level` is cycle 1 (the base anchor, in-zone-capable) or
    a later, chain-discovered cycle (original-only, no in-zone) is
    determined fresh on every call (`_is_base_anchor`), not stored
    anywhere -- it can't actually change once a specific structure is
    already being tracked, since the base anchor is a stable, monotonic
    fact once it exists, but re-deriving it is cheap and keeps this
    function free of any state beyond the candle history itself. (This
    only matters for the unlocked/racing path below -- the locked path
    never needs it, since `_reconstruct_locked_resolution` works
    directly from the winning POI's own identity.)"""
    if locked_structure is not None:
        return _reconstruct_locked_resolution(h4_candles, tolerance, key_level, locked_structure, enabled_4h_pois)

    atr_h4 = atr_series(h4_candles, period=14)
    is_base = _is_base_anchor(
        key_level, h4_candles, atr_h4, tolerance, daily_bias_direction, daily_rejection_h4_index, enabled_4h_pois,
    )

    if is_base:
        base = _resolve_from_key_level(
            key_level, h4_candles, atr_h4, tolerance, daily_bias_direction, enabled_4h_pois, daily_rejection_h4_index,
        )
    else:
        base = _resolve_chain_candidate(key_level, h4_candles)

    if not isinstance(base, H4Resolution):
        return base

    return _race_for_slot(
        base, is_base, h4_candles, atr_h4, tolerance, daily_bias_direction, daily_rejection_h4_index, enabled_4h_pois,
    )


def _next_chain_candidate(
    h4_candles: Sequence[Candle],
    atr_h4: Sequence[Optional[float]],
    tolerance: POITolerance,
    daily_bias_direction: Direction,
    after_index: int,
    formation_floor_index: int,
    enabled_4h_pois: FrozenSet[POIType],
) -> Optional[POI]:
    """The next repeated-Rule-C candidate after `after_index` (a previous
    cycle's own confirmation index) -- whichever confirms EARLIEST from
    the full 6-type, 4-per-direction pool (`_original_rejection_race`).

    Only ever meaningful to call once the previous cycle is already
    LOCKED (has taken its own 1H entry) -- see `derive_pair_cycles`'s own
    Phase B. Before that, this exact same pool/floor is ALSO what that
    previous cycle's own Rule B racing (`_race_for_slot`) searches -- so
    "the next cycle" only becomes a genuinely separate, independently
    trackable structure once the previous one stops racing for it (a
    still-racing cycle just absorbs whatever this would find as its own
    superseding candidate instead -- see the module's Rule B notes)."""
    pool = _original_rejection_race(
        h4_candles, atr_h4, tolerance, daily_bias_direction, after_index=after_index,
        formation_floor_index=formation_floor_index, enabled_types=enabled_4h_pois,
    )
    if not pool:
        return None
    candidate, _ = min(pool, key=lambda pair: pair[1].confirmation_index)
    return candidate


def has_h4_breakout(
    daily_bias_direction: Direction,
    h4_candles: Sequence[Candle],
    tolerance: POITolerance,
    daily_rejection_h4_index: int,
    enabled_4h_pois: FrozenSet[POIType],
) -> bool:
    """Whether the base 4H key level has broken out yet, independent of
    whether a rejection has since confirmed. `resolve_h4_validation`
    can't answer this on its own -- it returns None both when there's no
    breakout yet AND when there's a breakout but no rejection yet, which
    is exactly the distinction the orchestration layer needs to tell
    Stage.DAILY_CANDIDATE apart from Stage.H4_BREAKOUT for the admin
    "4H breakout occurred" notification."""
    atr_h4 = atr_series(h4_candles, period=14)
    raw_levels = _matching_key_levels(h4_candles, atr_h4, tolerance, Timeframe.H4, daily_bias_direction, enabled_4h_pois)
    prior = [p for p in raw_levels if p.formed_index < daily_rejection_h4_index]
    if not prior:
        return False
    base_key_level = max(prior, key=lambda p: p.formed_index)
    break_event = detect_break(base_key_level, h4_candles[base_key_level.formed_index + 1:], base_key_level.formed_index + 1)
    return break_event is not None


_RAW_TYPE_OF_FLIPPED = {flipped: raw for raw, flipped in FLIPPED_TYPE.items()}


def find_poi_by_identity(
    h4_candles: Sequence[Candle],
    tolerance: POITolerance,
    poi_type: POIType,
    formed_at,
    enabled_4h_pois: FrozenSet[POIType],
) -> Optional[POI]:
    """Re-locates a POI by (type, formed_at) -- used to reconstruct a
    tracked cycle's own identity from the ledger, which only persists
    these two primitives (not the POI object itself) across cycles/
    process restarts. Timestamps are stable across differently-sized
    candle-window fetches in a way raw array indices are not, which is
    why the ledger identifies a POI this way rather than by index.

    Handles all 6 types now, not just the 2 raw key-level types -- every
    cycle after the first can be anchored to any of OCL, Inverse OCL,
    RBS, SBR, resistance/support key level (see `_discover_h4_chain`).
    For a raw type (OCL/resistance/support), `formed_at` is the type's
    own formation time, found directly. For a flipped type (Inverse
    OCL/RBS/SBR), `formed_at` is the BREAK candle's own time (per
    `flip_poi_after_break`'s convention -- a flipped POI's `formed_at`
    IS its own break time) -- re-derived by re-running `detect_break` on
    every raw candidate of the corresponding pre-flip type and matching
    on the break candle's own time."""
    atr_h4 = atr_series(h4_candles, period=14)
    if poi_type == POIType.RESISTANCE_KEY_LEVEL:
        candidates = _matching_key_levels(h4_candles, atr_h4, tolerance, Timeframe.H4, Direction.BUY, enabled_4h_pois)
        return next((p for p in candidates if p.formed_at == formed_at), None)
    if poi_type == POIType.SUPPORT_KEY_LEVEL:
        candidates = _matching_key_levels(h4_candles, atr_h4, tolerance, Timeframe.H4, Direction.SELL, enabled_4h_pois)
        return next((p for p in candidates if p.formed_at == formed_at), None)
    if poi_type == POIType.OCL:
        if POIType.OCL not in enabled_4h_pois:
            return None
        candidates = detect_ocls(h4_candles, atr_h4, tolerance, Timeframe.H4)
        return next((p for p in candidates if p.formed_at == formed_at), None)

    raw_type = _RAW_TYPE_OF_FLIPPED.get(poi_type)
    if raw_type is None or raw_type not in enabled_4h_pois or poi_type not in enabled_4h_pois:
        return None
    raw_candidates = _all_raw_pois(h4_candles, atr_h4, tolerance, Timeframe.H4, enabled_4h_pois)
    for raw in raw_candidates:
        if raw.type != raw_type or raw.formed_index + 1 >= len(h4_candles):
            continue
        break_event = detect_break(raw, h4_candles[raw.formed_index + 1:], raw.formed_index + 1)
        if break_event is not None and break_event.break_candle.time == formed_at:
            return flip_poi_after_break(break_event)
    return None


def _find_reversal_index(
    parent_candles: Sequence[Candle],
    child_candles: Sequence[Candle],
    rejection: RejectionEvent,
) -> int:
    """The finer-grained (child-timeframe) index at which price actually
    reversed away from `rejection`'s own extreme -- NOT the confirming
    parent candle's own start time. The extreme can be reached mid-candle,
    well before that same parent candle finishes closing, so anchoring to
    the parent candle's start (the old, coarser approach) can be
    meaningfully earlier than when the reversal genuinely began. Timeframe-
    agnostic -- used for both Daily->4H (`daily_rejection_h4_index`) and
    4H->1H (`h4_rejection_h1_index`) cutoffs, since the same "extreme
    reached mid-candle" fact applies at every level of the cascade, not
    just the 4H->1H one.

    Scans the child candles that fall within the confirming parent
    candle's own span for whichever one first reaches `rejection.rejection_extreme`,
    and returns the index immediately after it -- the true reversal point.
    Falls back to the parent candle's own start-time index if the extreme
    can't be pinpointed at the finer granularity (e.g. missing child data
    for that span) -- the same anchor this replaces, used only as a safe
    degradation, never silently wrong in the other direction.
    """
    confirmation_time = rejection.confirmation_candle.time
    start_index = first_index_at_or_after(child_candles, confirmation_time)

    parent_index = first_index_at_or_after(parent_candles, confirmation_time)
    span_end_time = (
        parent_candles[parent_index + 1].time if parent_index + 1 < len(parent_candles) else None
    )
    end_index = (
        len(child_candles) if span_end_time is None
        else first_index_at_or_after(child_candles, span_end_time)
    )

    for i in range(start_index, end_index):
        c = child_candles[i]
        if rejection.direction == Direction.BUY:
            if c.low <= rejection.rejection_extreme:
                return i + 1
        else:
            if c.high >= rejection.rejection_extreme:
                return i + 1
    return start_index


def derive_pair_state(
    symbol: str,
    as_of_time: datetime,
    d1_candles: Sequence[Candle],
    h4_candles: Sequence[Candle],
    h1_candles: Sequence[Candle],
    config: PairConfig,
    reset_at: datetime,
    locked_key_level: Optional[POI] = None,
    last_signal_this_reset: Optional[EmittedSignalInfo] = None,
    next_weekend_close_at: Optional[datetime] = None,
) -> PairState:
    """The full Daily -> 4H -> 1H walk, re-derived fresh from candle
    history each call -- no mutated state machine, no I/O. Builds up
    `reasoning` incrementally as each stage resolves, per spec, so even a
    PairState that stops at an early stage carries whatever was already
    determined.

    `locked_key_level` is how a multi-cycle caller (`derive_pair_cycles`,
    the only real one) pins this call to one SPECIFIC, already-identified
    4H structure -- cycle 1's own base anchor or any later, chain-
    discovered cycle alike (see `resolve_h4_validation`). Left `None`,
    this call finds cycle 1's own base anchor fresh itself -- a
    convenience for direct/single-cycle callers, never used by
    `derive_pair_cycles` itself (which always resolves and passes an
    explicit one).

    `last_signal_this_reset` serves two purposes: the one-attempt-per-day
    stop-out gate (see `entry.has_stopped_out`, which correctly uses its
    `emitted_at` -- the order's own fill time), AND (via its own
    `locked_structure`) whether THIS structure has already taken its own
    1H entry -- once set, Rule B freezes for it, permanently and
    deterministically, to the exact structure `locked_structure` names
    (see `resolve_h4_validation`'s own docstring and
    `LockedStructureRef`'s).
    """
    reasoning = ReasoningTrail()
    state = PairState(symbol=symbol, as_of_time=as_of_time, stage=Stage.NONE, reasoning=reasoning)

    daily_bias = derive_daily_bias(
        d1_candles, config.poi_tolerance, config.poi_lookback_candles, config.enabled_daily_pois,
    )
    if daily_bias is None:
        return state

    state.daily_bias = daily_bias
    state.stage = Stage.DAILY_CANDIDATE
    reasoning.daily_poi_type = daily_bias.poi.type.value
    reasoning.daily_rejection_date = daily_bias.rejection.confirmation_candle.time.date().isoformat()

    daily_bias_direction = daily_bias.poi.direction
    # Anchored to when price actually reversed from the Daily rejection's
    # own extreme, not to the confirming Daily candle's own start time --
    # see _find_reversal_index. Bounds the 4H key-level search cutoff the
    # same way h4_rejection_h1_index bounds the 1H one.
    daily_rejection_h4_index = _find_reversal_index(d1_candles, h4_candles, daily_bias.rejection)

    if not has_h4_breakout(
        daily_bias_direction, h4_candles, config.poi_tolerance, daily_rejection_h4_index, config.enabled_4h_pois,
    ):
        return state
    state.stage = Stage.H4_BREAKOUT

    if locked_key_level is not None:
        key_level = locked_key_level
    else:
        atr_h4 = atr_series(h4_candles, period=14)
        key_level = _find_base_key_level(
            h4_candles, atr_h4, config.poi_tolerance, daily_bias_direction, daily_rejection_h4_index, config.enabled_4h_pois,
        )
        if key_level is None:
            return state

    h4_resolution = resolve_h4_validation(
        daily_bias_direction, h4_candles, config.poi_tolerance, daily_rejection_h4_index,
        config.enabled_4h_pois, key_level=key_level,
        locked_structure=(last_signal_this_reset.locked_structure if last_signal_this_reset is not None else None),
    )
    if isinstance(h4_resolution, DayKilled):
        state.day_killed = h4_resolution
        return state
    if h4_resolution is None:
        return state

    state.h4_resolution = h4_resolution
    state.stage = Stage.H4_REJECTION
    reasoning.h4_breakout_level = h4_resolution.key_level.alignment_price
    reasoning.h4_active_poi_level = h4_resolution.active_poi.alignment_price
    reasoning.h4_rejection_path = h4_resolution.path

    # Anchored to when price actually reversed from the 4H rejection's
    # own extreme, not to the confirming 4H candle's own start time --
    # see _find_reversal_index. This is what both the 1H key-level
    # search cutoffs AND QMR's invalidation timing window are bounded
    # against; QMR may complete before the confirming 4H candle itself
    # even finishes closing, as long as it's after the reversal.
    h4_rejection_h1_index = _find_reversal_index(h4_candles, h1_candles, h4_resolution.rejection)

    if not has_h1_breakout(daily_bias_direction, h1_candles, config.poi_tolerance, h4_rejection_h1_index):
        return state
    state.stage = Stage.H1_BREAKOUT

    entry_plan = derive_h1_entry(
        daily_bias_direction, config.entry_model_preference, h1_candles, h4_candles,
        config.poi_tolerance, config.zone_width_atr_multiplier, config.sl_buffer_pct,
        h4_rejection_h1_index, last_signal_this_reset=last_signal_this_reset,
    )
    if entry_plan is None:
        # Either genuinely blocked by the stop-out gate, or (rare) a
        # transient mismatch between has_h1_breakout's and
        # derive_h1_entry's own re-derivation. Either way, there's
        # nothing new to signal -- stay at H1_BREAKOUT.
        return state

    state.h1_key_level = entry_plan.h1_key_level
    state.h1_breakout = entry_plan.h1_breakout

    if last_signal_this_reset is not None:
        # Lock the committed order's numbers once a signal has actually
        # been sent for this reset window. derive_h1_entry recomputes
        # SL/TP fresh from the *latest* 1H ATR every cycle -- by design,
        # for restart-safety -- but an already-placed pending order's
        # SL/TP must never silently drift as new candles close: dedup in
        # `dispatch.plan_dispatch` compares these fields for exact
        # equality, so a drifted recomputation would look like a "new"
        # signal and get re-sent every cycle for as long as the
        # structure remains active. suggested_extended_tp is
        # deliberately excluded from this lock -- it's advisory (the
        # subscriber manually reviews/confirms it), not a committed
        # order value, so it should keep reflecting the current market.
        entry_price = last_signal_this_reset.entry_price
        sl_price = last_signal_this_reset.sl_price
        tp_price = last_signal_this_reset.tp_price
        entry_type = last_signal_this_reset.entry_type
        direction = last_signal_this_reset.direction
        risk_reward_ratio = abs(tp_price - entry_price) / abs(entry_price - sl_price)
    else:
        entry_price = entry_plan.entry_price
        sl_price = entry_plan.sl_price
        tp_price = entry_plan.tp_price
        entry_type = entry_plan.entry_type
        direction = entry_plan.direction
        risk_reward_ratio = entry_plan.risk_reward_ratio

    reasoning.h1_breakout_level = entry_plan.h1_key_level.alignment_price
    reasoning.entry_model_used = entry_type
    reasoning.entry_model_reason = entry_plan.entry_model_reason
    reasoning.zone_width_status = entry_plan.zone_width_status
    reasoning.risk_reward_ratio = risk_reward_ratio

    state.stage = Stage.SIGNAL_SENT
    state.pending_signal = SignalDraft(
        pair_id=config.id,
        pair_symbol=symbol,
        # NOT daily_bias_direction unconditionally -- QMR fades it (see
        # entry.py::EntryPlan.direction); RBS/SBR matches it. `direction`
        # here already reflects whichever is correct for this entry_type.
        direction=direction,
        entry_price=entry_price,
        sl_price=sl_price,
        tp_price=tp_price,
        entry_type=entry_type,
        expiry_time=compute_expiry_time(reset_at, config.broker_source, next_weekend_close_at),
        reasoning=reasoning,
        suggested_extended_tp=entry_plan.suggested_extended_tp,
    )
    return state


def derive_pair_cycles(
    symbol: str,
    as_of_time: datetime,
    d1_candles: Sequence[Candle],
    h4_candles: Sequence[Candle],
    h1_candles: Sequence[Candle],
    config: PairConfig,
    reset_at: datetime,
    tracked_cycles: Sequence[TrackedCycle],
    pair_stopped_out: bool,
    already_day_killed: bool = False,
    next_weekend_close_at: Optional[datetime] = None,
) -> MultiCycleState:
    """Step 4: the full multi-cycle Daily -> 4H -> 1H walk. There is no
    structurally distinct "continuation" mechanism -- QMC and
    continuation RBS/SBR are the exact same Stage 2->3 cascade
    `derive_pair_state` already implements, simply re-triggered from
    scratch, once per active 4H structure, every time a fresh one
    confirms within the same still-active daily bias. The only thing
    that changes between cycles is which key level/rejection extreme
    each one is anchored to -- `derive_pair_state`'s existing
    `locked_key_level` already resolves one cycle's own Stage 2/3 state
    correctly in isolation (its `has_h4_breakout` gate checks a
    pair-wide, monotonic fact -- the base structure has broken out --
    that stays true for the rest of the reset window once it's ever
    become true, so it's safe to reuse across every cycle, not just the
    one it was originally written for); this function is the
    orchestration layer on top, deciding WHICH cycles exist and calling
    `derive_pair_state` once per one.

    Every cycle already in `tracked_cycles` is re-derived fresh via
    `derive_pair_state`, each locked to its own key level AND passed its
    own `last_signal` -- whose `locked_structure` now gates Rule B (see
    `resolve_h4_validation`): a tracked cycle without its own signal yet
    keeps racing for its own slot (same-POI repeat, or a newer candidate
    superseding it) every time this is called, and freezes the
    moment it has one. An old, no-longer-preferred/superseded cycle's own
    pending order can still fill, stop out, or expire, so it keeps being
    tracked exactly like the current one (see the module docstring's Rule
    C notes: shifting focus never cancels an older pending order).

    Separately (unless `pair_stopped_out` or `already_day_killed`), AT
    MOST ONE genuinely new cycle is discovered per call:

      - If `tracked_cycles` is empty, cycle 1's own base anchor (if any
        currently exists) is tracked -- regardless of what it currently
        resolves to (its own Rule B racing, run via the very next
        `derive_pair_state` call this same function makes for it, may
        immediately show it as already superseded by something newer;
        that's correct, not a bug -- see below).

      - If every already-tracked cycle has already taken its own 1H
        entry (`last_signal is not None` for all of them -- i.e. the
        current "frontier" cycle is locked), the next repeated-Rule-C
        candidate after the frontier's own (freshly re-derived, via
        Phase A above) confirmation index is searched for
        (`_next_chain_candidate`) and, if found and not already tracked,
        added as a new cycle.

      - Otherwise (some tracked cycle -- the frontier -- is still
        unlocked), NOTHING new is searched for. This is deliberate, not
        an oversight: a still-racing cycle's own Rule B mechanism
        (`_race_for_slot`, inside `resolve_h4_validation`, run via Phase
        A above) searches this EXACT SAME pool from this EXACT SAME
        floor -- so "the next cycle" and "the frontier's own newer
        superseding candidate" are the same underlying event until the
        frontier locks. Trying to also discover it here as a SEPARATE
        cycle would double-track the same structure under two different
        identities. Only once the frontier locks (an entry has actually
        been placed for it, so its own slot must no longer be disturbed)
        does the same candidate become eligible to be tracked as its own
        genuinely separate cycle -- see `_next_chain_candidate`'s own
        docstring.

    `day_killed` on the result is pair-wide: a full invalidation on ANY
    cycle's own resolution -- tracked or new -- is surfaced once at the
    top level, never per-cycle (see `resolve_h4_validation`'s own notes
    on why this only ever propagates from whichever structure is
    actually tracked). It's also naturally stable and re-derivable on
    its own once true (a swept zone stays swept), so `already_day_killed`
    only exists to also apply this call's OWN suppression behavior
    without needing to re-discover it via a locked cycle first.

    `pair_stopped_out` and `already_day_killed` each suppress new-cycle
    detection entirely (no cycle may place a new entry once either is
    true) and, for every already-tracked cycle that doesn't already have
    its own signal, null out `pending_signal` on that cycle's
    freshly-derived state -- so a cancelled cycle, or any cycle once the
    whole pair is dead for the day, can never place a fresh entry even
    if its own Stage 3 search would otherwise succeed right now.
    """
    daily_bias = derive_daily_bias(
        d1_candles, config.poi_tolerance, config.poi_lookback_candles, config.enabled_daily_pois,
    )
    if daily_bias is None:
        return MultiCycleState(daily_bias=None, day_killed=None, cycles=[])

    blocked = pair_stopped_out or already_day_killed
    cycles: List[PairCycleState] = []
    day_killed: Optional[DayKilled] = None
    tracked_identities = {(t.key_level_type, t.key_level_formed_at) for t in tracked_cycles}

    for tracked in tracked_cycles:
        key_level = find_poi_by_identity(
            h4_candles, config.poi_tolerance, tracked.key_level_type,
            tracked.key_level_formed_at, config.enabled_4h_pois,
        )
        if key_level is None:
            continue  # not detectable in the current candle window -- shouldn't happen mid-reset, skip defensively

        state = derive_pair_state(
            symbol=symbol, as_of_time=as_of_time, d1_candles=d1_candles, h4_candles=h4_candles, h1_candles=h1_candles,
            config=config, reset_at=reset_at, locked_key_level=key_level,
            last_signal_this_reset=tracked.last_signal, next_weekend_close_at=next_weekend_close_at,
        )
        if state.day_killed is not None:
            day_killed = state.day_killed
        if blocked and tracked.last_signal is None:
            state.pending_signal = None
        cycles.append(PairCycleState(
            key_level_type=tracked.key_level_type, key_level_formed_at=tracked.key_level_formed_at,
            is_new=False, state=state,
        ))

    if not blocked:
        daily_rejection_h4_index = _find_reversal_index(d1_candles, h4_candles, daily_bias.rejection)
        atr_h4 = atr_series(h4_candles, period=14)

        new_key_level: Optional[POI] = None
        if not tracked_cycles:
            new_key_level = _find_base_key_level(
                h4_candles, atr_h4, config.poi_tolerance, daily_bias.poi.direction, daily_rejection_h4_index, config.enabled_4h_pois,
            )
        elif all(t.last_signal is not None for t in tracked_cycles):
            frontier_index = max(
                (c.state.h4_resolution.rejection.confirmation_index for c in cycles if isinstance(c.state.h4_resolution, H4Resolution)),
                default=None,
            )
            if frontier_index is not None:
                candidate = _next_chain_candidate(
                    h4_candles, atr_h4, config.poi_tolerance, daily_bias.poi.direction,
                    after_index=frontier_index, formation_floor_index=daily_rejection_h4_index,
                    enabled_4h_pois=config.enabled_4h_pois,
                )
                identity = (candidate.type, candidate.formed_at) if candidate is not None else None
                if identity is not None and identity not in tracked_identities:
                    new_key_level = candidate

        if new_key_level is not None:
            state = derive_pair_state(
                symbol=symbol, as_of_time=as_of_time, d1_candles=d1_candles, h4_candles=h4_candles, h1_candles=h1_candles,
                config=config, reset_at=reset_at, locked_key_level=new_key_level,
                last_signal_this_reset=None, next_weekend_close_at=next_weekend_close_at,
            )
            if state.day_killed is not None:
                day_killed = state.day_killed
            if isinstance(state.h4_resolution, H4Resolution):
                cycles.append(PairCycleState(
                    key_level_type=new_key_level.type, key_level_formed_at=new_key_level.formed_at,
                    is_new=True, state=state,
                ))

    return MultiCycleState(daily_bias=daily_bias, day_killed=day_killed, cycles=cycles)
