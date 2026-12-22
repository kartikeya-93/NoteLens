import unittest

from backend.app.services.ocr import layout_reading_order, orient_text_fragments, prefer_reading, reading_order, tesseract_fragments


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


class ReadingLayoutTests(unittest.TestCase):
    def setUp(self):
        self.left = [f"First column line {index}" for index in range(6)]
        self.right = [f"Second column line {index}" for index in range(6)]
        self.fragments = [
            {"text": text, "x": x, "y": 0.80 - index * 0.10, "width": 0.30, "height": 0.02}
            for column, x in ((self.left, 0.10), (self.right, 0.55))
            for index, text in enumerate(column)
        ]

    def test_reads_both_columns_between_the_heading_and_footer(self):
        self.fragments.extend([
            {"text": "Notes on this topic", "x": 0.10, "y": 0.93, "width": 0.75, "height": 0.02},
            {"text": "End of these notes", "x": 0.10, "y": 0.15, "width": 0.75, "height": 0.02},
        ])
        expected = "\n".join(["Notes on this topic", *self.left, *self.right, "End of these notes"])
        self.assertEqual(layout_reading_order(self.fragments), expected)

    def test_keeps_row_order_when_a_line_crosses_the_gutter(self):
        self.fragments.append(
            {"text": "One long line of notes", "x": 0.10, "y": 0.55, "width": 0.75, "height": 0.02},
        )
        self.assertEqual(layout_reading_order(self.fragments), reading_order(self.fragments))

    def test_keeps_overlapping_horizontal_spans_on_separate_rows(self):
        fragments = [
            {"text": "first row", "x": 0.33, "y": 0.80, "width": 0.42, "height": 0.045},
            {"text": "second row", "x": 0.10, "y": 0.778, "width": 0.42, "height": 0.045},
            {"text": "continued", "x": 0.60, "y": 0.772, "width": 0.26, "height": 0.029},
        ]
        self.assertEqual(reading_order(fragments), "first row\nsecond row continued")


class ReadingComparisonTests(unittest.TestCase):
    def test_prefers_the_raw_crop_when_its_confident_text_coverage_is_close(self):
        cleaned = [{"text": "loop", "confidence": 1.0}]
        original = [{"text": "Loop", "confidence": 0.96}]

        self.assertIs(prefer_reading(cleaned, original, cropped=True), original)
        self.assertIs(prefer_reading(cleaned, original, cropped=False), cleaned)
        self.assertIs(prefer_reading(cleaned, [], cropped=True), cleaned)


class TesseractLineTests(unittest.TestCase):
    def test_groups_words_and_maps_pixel_boxes_to_the_scan(self):
        tsv = "\n".join([
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
            "4\t1\t1\t1\t1\t0\t10\t20\t100\t20\t-1\t",
            '5\t1\t1\t1\t1\t1\t10\t20\t40\t20\t80\t"Cut',
            "5\t1\t1\t1\t1\t2\t55\t22\t55\t17\t90\tvertices",
            "5\t1\t1\t1\t2\t1\t10\t60\t50\t20\t95\tExample",
        ])
        first, second = tesseract_fragments(tsv, (200, 100))
        self.assertEqual(first, {
            "text": '"Cut vertices', "confidence": 0.85, "x": 0.05, "y": 0.7, "width": 0.5, "height": 0.2,
        })
        self.assertEqual(second["text"], "Example")
