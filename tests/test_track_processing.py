import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from line_tracking import TrackReading


def reading(left_outer, left_inner, right_inner, right_outer):
    return TrackReading.from_raw_values([left_outer, left_inner, right_inner, right_outer])


class TrackProcessingTests(unittest.TestCase):
    def test_majority_filter_rejects_single_sample_noise(self):
        from track_processing import TrackSignalFilter

        sensor_filter = TrackSignalFilter(window_size=3)
        sensor_filter.update(reading(1, 0, 0, 1))
        sensor_filter.update(reading(0, 0, 0, 1))
        stable = sensor_filter.update(reading(1, 0, 0, 1))

        self.assertFalse(stable.black["left_outer"])
        self.assertTrue(stable.black["left_inner"])
        self.assertTrue(stable.black["right_inner"])

    def test_line_error_estimator_tracks_error_and_derivative(self):
        from track_processing import LineErrorEstimator, TrackSignalFilter

        sensor_filter = TrackSignalFilter(window_size=1)
        estimator = LineErrorEstimator()
        centered = estimator.update(sensor_filter.update(reading(1, 0, 0, 1)), 0.1)
        right = estimator.update(sensor_filter.update(reading(1, 1, 0, 1)), 0.1)

        self.assertEqual(centered.error, 0.0)
        self.assertTrue(centered.center_visible)
        self.assertGreater(right.error, 0.0)
        self.assertGreater(right.derivative, 0.0)

    def test_line_error_estimator_preserves_last_bias_when_line_is_lost(self):
        from track_processing import LineErrorEstimator, TrackSignalFilter

        sensor_filter = TrackSignalFilter(window_size=1)
        estimator = LineErrorEstimator()
        estimator.update(sensor_filter.update(reading(0, 1, 1, 1)), 0.1)
        lost = estimator.update(sensor_filter.update(reading(1, 1, 1, 1)), 0.1)

        self.assertFalse(lost.line_visible)
        self.assertLess(lost.error, 0.0)
        self.assertEqual(lost.derivative, 0.0)


if __name__ == "__main__":
    unittest.main()
