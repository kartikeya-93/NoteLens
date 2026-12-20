import unittest

from backend.app.services.ocr import orient_text_fragments, reading_order


class ReadingOrientationTests(unittest.TestCase):
    def test_restores_line_order_on_a_rotated_page(self):
        lines = ["First line of the note", "Second line of the note", "Last line of the note"]
        boxes = {
            90: ((0.175, 0.475, 0.775), (0.4, 0.4, 0.4), 0.05, 0.6),
            180: ((0.3, 0.3, 0.3), (0.2, 0.5, 0.8), 0.6, 0.05),
            270: ((0.775, 0.475, 0.175), (0.6, 0.6, 0.6), 0.05, 0.6),
        }
        for rotation, (lefts, centers_y, width, height) in boxes.items():
            with self.subTest(rotation=rotation):
                fragments = [
                    {"text": text, "x": x, "y": y, "height": height, "width": width,
                     "readingRotation": rotation}
                    for text, x, y in zip(lines, lefts, centers_y, strict=True)
                ]
                self.assertEqual(reading_order(orient_text_fragments(fragments)), "\n".join(lines))

    def test_preserves_positions_when_text_directions_conflict(self):
        fragments = [
            {"text": "Text with this orientation", "x": 0.1, "y": 0.7, "height": 0.05,
             "width": 0.5, "readingRotation": 0},
            {"text": "Text with that orientation", "x": 0.1, "y": 0.4, "height": 0.05,
             "width": 0.5, "readingRotation": 180},
        ]
        self.assertEqual(orient_text_fragments(fragments), fragments)
