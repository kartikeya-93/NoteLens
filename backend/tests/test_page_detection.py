import unittest

import cv2
import numpy as np

from backend.app.pipeline.scan import detect_page


def low_contrast_photo(corners: list[list[int]]) -> np.ndarray:
    photo = np.full((480, 400), 92, dtype=np.uint8)
    cv2.fillConvexPoly(photo, np.array(corners, dtype=np.int32), 123)
    cv2.putText(photo, "NOTES", (90, 160), cv2.FONT_HERSHEY_SIMPLEX, 1.4, 60, 2, cv2.LINE_AA)
    return photo


class PageDetectionTests(unittest.TestCase):
    def test_crops_a_page_with_weak_edges(self):
        corners = [[54, 68], [319, 51], [347, 418], [34, 433]]
        result = detect_page(low_contrast_photo(corners))
        self.assertIsNotNone(result)
        self.assertLess(np.max(np.linalg.norm(result - corners, axis=1)), 12)

    def test_leaves_a_page_that_extends_out_of_frame(self):
        corners = [[54, 68], [319, 51], [347, 500], [34, 500]]
        self.assertIsNone(detect_page(low_contrast_photo(corners)))
