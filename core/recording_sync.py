"""Integer-nanosecond matching for independently indexed recording streams."""

from bisect import bisect_left
from dataclasses import dataclass
from operator import index

import numpy as np

from core.cancellation import check_cancel
from core.io.recording_types import FrameRef


class TimestampMatcher:
    """Match corrected stream times to another stream's requested timestamp.

    ``offset_ns`` is added to this stream's timestamps. Device mode excludes
    frames without device timestamps. Ties select the earlier corrected time,
    then the lowest ``FrameRef.index`` for duplicate times. The returned index
    is the source frame index, regardless of the order of ``refs``.
    """

    def __init__(self, refs: list[FrameRef], basis: str = "record", offset_ns: int = 0):
        if basis not in ("record", "device"):
            raise ValueError("Timestamp basis must be 'record' or 'device'.")
        offset_ns = index(offset_ns)
        entries = []
        for ref in refs:
            stamp = ref.record_time_ns if basis == "record" else ref.timestamp_ns
            if stamp is not None:
                entries.append((index(stamp) + offset_ns, index(ref.index)))
        entries.sort()
        # One entry per time also makes predecessor searches choose the first
        # original frame index when there are duplicate timestamps.
        self._timestamps = []
        self._indices = []
        for stamp, frame_index in entries:
            if not self._timestamps or stamp != self._timestamps[-1]:
                self._timestamps.append(stamp)
                self._indices.append(frame_index)

    def closest(self, timestamp_ns: int, tolerance_ns: int | None) -> tuple[int, int] | None:
        """Return (original frame index, matched time minus requested time).

        Tolerance is nonnegative and inclusive; None reports the nearest frame
        without a cutoff (for navigation and unmatched-frame diagnostics).
        All arithmetic uses integers,
        preserving single nanoseconds at epoch-sized timestamps.
        """
        timestamp_ns = index(timestamp_ns)
        if tolerance_ns is not None:
            tolerance_ns = index(tolerance_ns)
            if tolerance_ns < 0:
                raise ValueError("Timestamp tolerance must be nonnegative.")
        if not self._timestamps:
            return None
        insertion = bisect_left(self._timestamps, timestamp_ns)
        candidates = range(max(0, insertion - 1), min(len(self._timestamps), insertion + 1))
        best = min(candidates, key=lambda position: (abs(self._timestamps[position] - timestamp_ns),
                                                    self._timestamps[position]))
        delta = self._timestamps[best] - timestamp_ns
        if tolerance_ns is not None and abs(delta) > tolerance_ns:
            return None
        return self._indices[best], delta


@dataclass
class SyncReport:
    frame: np.ndarray
    counterpart: np.ndarray
    delta_ms: np.ndarray
    matched: np.ndarray
    median_ms: float
    p95_ms: float
    offset_ns: int
    tolerance_ns: int
    cadence_ms: float
    gaps: int
    reversed: int

    @property
    def ratio(self):
        return float(self.matched.mean())

    @property
    def missing(self):
        return int(np.isnan(self.delta_ms).sum())

    def csv_rows(self):
        yield "frame,nearest_frame,offset_ms,tolerance_ms,corrected_delta_ms,matched\n"
        for index, other, delta, ok in zip(self.frame, self.counterpart, self.delta_ms, self.matched):
            pair = "" if other < 0 else str(other+1)
            value = "" if np.isnan(delta) else f"{delta:.6f}"
            yield (f"{index+1},{pair},{self.offset_ns/1e6:.6f},{self.tolerance_ns/1e6:.6f},"
                   f"{value},{int(ok)}\n")


def diagnose_sync(primary, secondary, basis, offset_ns, tolerance_ns, *, cancel=None, progress=None):
    """Evaluate playback's nearest-frame rule and test a small, local clock adjustment."""
    if not primary or not secondary:
        raise ValueError("请选择两条有帧的数据流。")
    check_cancel(cancel)
    matcher = TimestampMatcher(secondary, basis)
    if not matcher._timestamps:
        raise ValueError("对照流缺少这类时间戳，请切换时间基准。")
    times = [ref.record_time_ns if basis == "record" else ref.timestamp_ns for ref in primary]
    available = [int(t) for t in times if t is not None]
    if not available:
        raise ValueError("主视图缺少这类时间戳，请切换时间基准。")
    intervals = np.fromiter((b-a for a, b in zip(available, available[1:])), np.float64)
    positive = intervals[intervals > 0]
    cadence = float(np.median(positive)) if len(positive) else 0.
    gaps = int(np.count_nonzero(intervals > cadence*1.8))
    reversed_count = int(np.count_nonzero(intervals < 0))
    frames = np.fromiter((r.index for r in primary), np.int64)

    def evaluate(offset, start):
        other = np.full(len(times), -1, np.int64)
        delta = np.full(len(times), np.nan)
        for i, stamp in enumerate(times):
            if i % 2048 == 0:
                check_cancel(cancel)
                if progress:
                    progress(start + .45*i/len(times))
            if stamp is not None:
                other[i], delta[i] = matcher.closest(int(stamp) - offset, None)
        ok = np.abs(delta) <= tolerance_ns
        median, p95 = np.nanpercentile(np.abs(delta), [50, 95])
        return SyncReport(frames, other, delta/1e6, ok, median/1e6, p95/1e6, offset,
                          tolerance_ns, cadence/1e6, gaps, reversed_count)

    report = evaluate(offset_ns, .05)
    proposal = None
    stamps = matcher._timestamps
    if len(stamps) >= 3:
        # Ignore non-overlapping tails. Periodic data alone cannot identify a whole-frame shift.
        period = float(np.median(np.fromiter((b-a for a, b in zip(stamps, stamps[1:])), np.float64)))
        local = np.abs(report.delta_ms)*1e6 < period*.48
        if local.sum() >= max(3, .35*len(available)) and len(np.unique(report.counterpart[local])) >= 3:
            correction = round(float(np.median(report.delta_ms[local])) * 1000) * 1000
            candidate = int(offset_ns - correction)
            if correction and abs(candidate) <= 10**14:
                updated = evaluate(candidate, .55)
                if (updated.median_ms < report.median_ms and updated.ratio >= report.ratio
                        and updated.p95_ms <= report.p95_ms + .001):
                    proposal = updated
    check_cancel(cancel)
    if progress:
        progress(1.)
    return report, proposal
