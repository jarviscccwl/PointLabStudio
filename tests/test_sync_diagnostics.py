import numpy as np
import pytest

from core.cancellation import OperationCancelled
from core.io.recording_types import FrameRef
from core.recording_sync import diagnose_sync


def stream(lags, index=10):
    epoch = 1_900_000_000_000_000_001
    return [FrameRef(i+index, epoch+i*30_000_000,
                     None if lag is None else epoch+i*30_000_000+lag)
            for i, lag in enumerate(lags)]


def test_local_offset_suggestion_is_relative_to_current_setting():
    left = stream([0]*12)
    right = stream([3_500_001]*12)
    original, guess = diagnose_sync(left, right, "record", -500_000, 1_000_000)
    assert original.median_ms == 3.000001 and original.ratio == 0
    assert guess.offset_ns == -3_500_000
    assert guess.median_ms == .000001 and guess.ratio == 1
    assert next(iter(guess.csv_rows())).startswith("frame,nearest_frame")
    np.testing.assert_array_equal(guess.counterpart, np.arange(10, 22))


def test_report_preserves_missing_frames_outliers_and_epoch_precision():
    left = stream([0, 0, None, 0, 0, 0])
    right = stream([0, 4, 0, 0, None, 20])
    report, guess = diagnose_sync(left, right, "record", 0, 4)
    assert report.missing == 1 and report.gaps == 1
    assert report.matched.tolist() == [True, True, False, True, False, False]
    assert report.counterpart.tolist() == [10, 11, -1, 13, 13, 15]
    assert guess is None
    assert list(report.csv_rows())[3] == "13,,0.000000,0.000004,,0\n"
    report, _ = diagnose_sync(left, right, "device", 0, 0)
    assert report.ratio == 1


def test_no_suggestion_for_disjoint_or_ambiguous_times():
    for offset in (15_000_000, 2_000_000_000):
        _, guess = diagnose_sync(stream([0]*12), stream([offset]*12), "record", 0, 50_000_000)
        assert guess is None
    with pytest.raises(ValueError, match="时间戳"):
        diagnose_sync(stream([0]), stream([None]), "record", 0, 0)
    with pytest.raises(OperationCancelled):
        diagnose_sync(stream([0]), stream([0]), "record", 0, 0, cancel=lambda: True)
