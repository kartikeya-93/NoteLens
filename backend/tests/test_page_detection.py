import unittest
from unittest.mock import patch

import cv2
import numpy as np

from backend.app.pipeline.scan import choose_estimated_page, clean_page, detect_page, find_page_by_binding, scan_page


def low_contrast_photo(corners: list[list[int]]) -> np.ndarray:
    photo = np.full((480, 400), 92, dtype=np.uint8)
    cv2.fillConvexPoly(photo, np.array(corners, dtype=np.int32), 123)
    cv2.putText(photo, "NOTES", (90, 160), cv2.FONT_HERSHEY_SIMPLEX, 1.4, 60, 2, cv2.LINE_AA)
    return photo


def colored_note_photo() -> tuple[np.ndarray, np.ndarray]:
    photo = np.empty((650, 850, 3), dtype=np.uint8)
    photo[:] = (210, 176, 131)
    corners = np.array([[80, 100], [390, 80], [405, 540], [69, 557]], dtype=np.int32)
    cv2.fillConvexPoly(photo, corners, (104, 198, 133))
    cv2.putText(photo, "Lecture notes", (108, 180), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (55, 66, 59), 2)
    return photo, corners


def spiral_notebook_photo(binding_slant: int, loop_gap: int) -> tuple[np.ndarray, np.ndarray]:
    photo = np.full((900, 680), 45, dtype=np.uint8)
    binding_bottom = 145 - binding_slant
    facing_page = np.array([[0, 218], [145, 208], [binding_bottom, 845], [0, 839]], dtype=np.int32)
    corners = np.array([[145, 208], [540, 185], [638, 817], [binding_bottom, 845]], dtype=np.int32)
    cv2.fillConvexPoly(photo, facing_page, 200)
    cv2.fillConvexPoly(photo, corners, 200)
    for y in range(212, 847, loop_gap):
        x = 145 - round(binding_slant * (y - 208) / 637)
        cv2.line(photo, (x - 8, y), (x + 8, y), 110, 1)
    for y in range(290, 800, 55):
        cv2.putText(photo, "Study notes", (185, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, 48, 2)
    return photo, corners


def open_notebook_photo(facing_margin: int = 0) -> tuple[np.ndarray, np.ndarray]:
    photo = np.full((900, 680), 48, dtype=np.uint8)
    complete_page = np.array([[177, 241], [522, 221], [614, 793], [139, 815]], dtype=np.int32)
    facing_page = np.array([[facing_margin, 228], [177, 241], [139, 815], [facing_margin, 826]], dtype=np.int32)
    cv2.fillConvexPoly(photo, facing_page, 191)
    cv2.fillConvexPoly(photo, complete_page, 200)
    for y in range(242, 816, 16):
        x = 169 - round(38 * (y - 241) / (815 - 241))
        cv2.ellipse(photo, (x, y), (19, 3), 0, 0, 360, 55, 3)
    for y in range(360, 800, 43):
        cv2.putText(photo, "Study notes", (210, y), cv2.FONT_HERSHEY_SIMPLEX, 0.78, 48, 2)
    return photo, complete_page


def shadowed_page_photo(corners: np.ndarray, *, printed_border: bool = False) -> np.ndarray:
    page = np.full((640, 480), 219, dtype=np.uint8)
    for y in range(27, 599, 25):
        cv2.line(page, (12, y), (469, y), 211, 1)
    for week, y in enumerate(range(73, 598, 37), 1):
        cv2.putText(page, f"Week {week}: class notes", (38, y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, 44, 1, cv2.LINE_AA)
    if printed_border:
        cv2.rectangle(page, (30, 28), (454, 616), 158, 3)
    y, x = np.ogrid[:640, :480]
    shade = 39 if printed_border else 49
    shaded = np.clip(page.astype(np.int16) - shade * (x + 0.14 * y > 258), 0, 255).astype(np.uint8)
    transform = cv2.getPerspectiveTransform(np.float32([[0, 0], [479, 0], [479, 639], [0, 639]]), corners)
    gray = cv2.warpPerspective(shaded, transform, (800, 1040), borderValue=194)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def faint_margin_photo() -> tuple[np.ndarray, np.ndarray]:
    width, height = 800, 1040
    y, x = np.ogrid[:height, :width]
    surface = 170 + 4 * np.sin(x / 32 + y / 160) + 5 * np.sin(y / 300)
    photo = (surface[:, :, None] + [0, -2, 6]).astype(np.uint8)
    page = np.full((640, 480), 223, dtype=np.uint8)
    cv2.rectangle(page, (30, 28), (454, 616), 162, 2)
    for row in range(70, 590, 36):
        cv2.putText(page, "Chapter notes and examples", (40, row),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.69, 60, 2)
    row, column = np.ogrid[:640, :480]
    page = np.clip(page.astype(np.int16) - 49 * (column + 0.14 * row > 258), 0, 255).astype(np.uint8)
    corners = np.float32([[119, 222], [715, 200], [664, 820], [132, 947]])
    transform = cv2.getPerspectiveTransform(np.float32([[0, 0], [479, 0], [479, 639], [0, 639]]), corners)
    size = (width, height)
    paper = cv2.warpPerspective(np.ones_like(page), transform, size, flags=cv2.INTER_NEAREST) != 0
    projected = cv2.warpPerspective(page, transform, size)
    photo[paper] = projected[paper, None]
    return photo, corners


class PageDetectionTests(unittest.TestCase):
    def test_estimated_page_needs_agreement_for_automatic_cropping(self):
        preview = np.full((480, 600), 60, dtype=np.uint8)
        corners = np.array([[93, 70], [499, 75], [494, 407], [101, 404]], dtype=np.float32)
        cv2.fillConvexPoly(preview, corners.astype(np.int32), 205)

        suggested, confirmed = choose_estimated_page(preview, [corners])
        np.testing.assert_array_equal(suggested, corners)
        self.assertFalse(confirmed)

        accepted, confirmed = choose_estimated_page(preview, [corners, corners + 2])
        self.assertIsNotNone(accepted)
        self.assertTrue(confirmed)

        border = corners.copy()
        border[0, 0] = 0
        self.assertEqual(choose_estimated_page(preview, [border]), (None, False))

    def test_cleanup_keeps_faint_blue_pen_without_darkening_the_paper(self):
        photo = np.full((400, 460, 3), (215, 225, 232), dtype=np.uint8)
        cv2.putText(photo, "Blue pen", (100, 160), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (213, 214, 196), 2)
        gray = cv2.cvtColor(photo, cv2.COLOR_BGR2GRAY)
        foreground = np.any(photo != photo[0, 0], axis=2)

        cleaned = clean_page(gray, color=photo)

        self.assertLess(np.median(cleaned[foreground]), np.median(clean_page(gray)[foreground]) - 15)
        self.assertEqual(int(cleaned[30, 30]), 255)

    def test_preserves_writing_on_the_shadowed_half_of_a_page(self):
        photo = np.full((720, 1000, 3), 62, dtype=np.uint8)
        cv2.rectangle(photo, (75, 55), (999, 675), (157, 157, 157), -1)
        cv2.rectangle(photo, (75, 55), (490, 675), (227, 227, 227), -1)
        for row in range(8):
            for x, text in ((105, "Notes from class"), (545, "More notes on the same sheet")):
                cv2.putText(photo, text, (x, 120 + row * 63), cv2.FONT_HERSHEY_SIMPLEX,
                            0.75, (55, 55, 55), 2, cv2.LINE_AA)

        for rotated in (False, True):
            with self.subTest(rotated=rotated):
                frame = cv2.rotate(photo, cv2.ROTATE_90_CLOCKWISE) if rotated else photo
                scan = scan_page(frame)
                self.assertIsNone(scan.corners)
                self.assertIsNotNone(scan.suggested_corners)
                self.assertEqual(scan.clean.shape, frame.shape[:2])

    def test_crops_a_page_with_weak_edges(self):
        corners = [[54, 68], [319, 51], [347, 418], [34, 433]]
        result = detect_page(low_contrast_photo(corners))
        self.assertIsNotNone(result)
        self.assertLess(np.max(np.linalg.norm(result - corners, axis=1)), 12)

    def test_recovers_a_skewed_page_across_a_hard_shadow(self):
        corners = np.float32([[187, 168], [637, 80], [693, 881], [112, 906]])
        result = scan_page(shadowed_page_photo(corners))

        self.assertIsNotNone(result.corners)
        intersection, _ = cv2.intersectConvexConvex(corners, result.corners)
        union = cv2.contourArea(corners) + cv2.contourArea(result.corners) - intersection
        self.assertGreater(intersection / union, 0.92)

    def test_automatically_crops_a_page_whose_shadow_blends_into_the_background(self):
        photo, corners = faint_margin_photo()

        result = scan_page(photo)

        self.assertIsNotNone(result.corners)
        self.assertIsNone(result.suggested_corners)
        intersection, _ = cv2.intersectConvexConvex(corners, result.corners)
        union = cv2.contourArea(corners) + cv2.contourArea(result.corners) - intersection
        self.assertGreater(intersection / union, 0.89)
        self.assertGreater(intersection / cv2.contourArea(corners), 0.97)

    def test_keeps_both_halves_when_rotated_views_disagree_on_a_shadow(self):
        corners = np.float32([[212, 218], [680, 78], [752, 830], [266, 945]])
        photo = shadowed_page_photo(corners, printed_border=True)

        result = scan_page(photo)

        self.assertIsNone(result.corners)
        self.assertEqual(result.clean.shape, photo.shape[:2])

    def test_learned_outline_does_not_extend_a_crop_past_a_confirmed_spiral(self):
        photo, corners = open_notebook_photo()
        larger = corners.astype(np.float32)
        larger[[0, 3], 0] -= 70
        with patch("backend.app.pipeline.scan.predict_page", return_value=(larger, 4)):
            result = scan_page(cv2.cvtColor(photo, cv2.COLOR_GRAY2BGR))

        self.assertIsNotNone(result.corners)
        self.assertLess(np.max(np.linalg.norm(result.corners - corners, axis=1)), 21)

    def test_keeps_full_frame_when_paper_continues_past_a_printed_border(self):
        photo = np.full((640, 500), 40, dtype=np.uint8)
        photo[:614, 12:490] = 200
        cv2.rectangle(photo, (24, 12), (475, 588), 187, 22)
        cv2.rectangle(photo, (34, 21), (465, 578), 200, -1)
        cv2.rectangle(photo, (36, 22), (463, 576), 80, 3)
        cv2.putText(photo, "Notebook", (120, 255), cv2.FONT_HERSHEY_SIMPLEX, 1.5, 60, 3, cv2.LINE_AA)

        result = scan_page(cv2.cvtColor(photo, cv2.COLOR_GRAY2BGR))
        self.assertIsNone(result.corners)
        self.assertIsNone(result.suggested_corners)
        self.assertEqual(result.clean.shape, photo.shape)

    def test_joins_page_edges_when_shadows_and_occlusions_break_the_contour(self):
        height, width = 650, 820
        photo = np.full((height, width), 139, dtype=np.uint8)
        corners = np.float32([[215, 75], [640, 105], [605, 590], [175, 563]])
        cv2.fillConvexPoly(photo, corners.astype(np.int32), 206)
        for row in range(6):
            cv2.putText(photo, "Handwritten lecture notes", (240, 170 + row * 65),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.75, 65, 2, cv2.LINE_AA)
        y, x = np.indices(photo.shape)
        shadow = np.clip((x - 350 + 0.32 * y) / 40, 0, 1)
        photo = np.uint8(np.maximum(0, photo.astype(np.float32) - shadow * 64))
        for point in corners[[0, 2]].astype(int):
            cv2.circle(photo, tuple(point), 61, 137, -1)

        for angle in (0, 17):
            with self.subTest(angle=angle):
                transform = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1)
                rotated = cv2.warpAffine(photo, transform, (width, height), borderValue=139)
                expected = cv2.transform(corners[None], transform)[0]
                detected = detect_page(rotated)
                self.assertIsNotNone(detected)
                shared, _ = cv2.intersectConvexConvex(detected, expected)
                union = cv2.contourArea(detected) + cv2.contourArea(expected) - shared
                self.assertGreater(shared / union, 0.97)

    def test_crops_light_paper_on_a_similarly_light_background(self):
        photo = np.full((640, 900), 193, dtype=np.uint8)
        photo[:, :58] = 159
        corners = np.array([[47, 63], [852, 65], [860, 582], [43, 580]], dtype=np.int32)
        cv2.polylines(photo, [corners], True, 158, 5)
        cv2.fillConvexPoly(photo, corners, 201)
        for row in range(5):
            y = 195 + row * 55
            cv2.line(photo, (125, y), (757, y + 3), 122, 1)
        cv2.putText(photo, "Study notes", (125, 170), cv2.FONT_HERSHEY_SIMPLEX, 1.4, 36, 2)

        result = detect_page(photo)
        self.assertIsNotNone(result)
        self.assertLess(np.max(np.linalg.norm(result - corners, axis=1)), 12)

    def test_leaves_a_page_that_extends_out_of_frame(self):
        corners = [[54, 68], [319, 51], [347, 500], [34, 500]]
        self.assertIsNone(detect_page(low_contrast_photo(corners)))

    def test_crops_a_small_page_on_a_wide_background(self):
        photo = np.full((440, 720), 120, dtype=np.uint8)
        corners = np.array([[445, 111], [570, 103], [593, 333], [430, 345]], dtype=np.int32)
        cv2.fillConvexPoly(photo, corners, 206)
        cv2.putText(photo, "Notes", (453, 163), cv2.FONT_HERSHEY_SIMPLEX, 0.9, 46, 2)

        result = detect_page(photo)
        self.assertIsNotNone(result)
        self.assertLess(np.max(np.linalg.norm(result - corners, axis=1)), 5)

    def test_preserves_a_full_frame_page_with_a_printed_box(self):
        for top_left, bottom_right in (((260, 110), (430, 330)), ((70, 40), (650, 330))):
            with self.subTest(top_left=top_left, bottom_right=bottom_right):
                photo = np.full((440, 720), 206, dtype=np.uint8)
                cv2.rectangle(photo, top_left, bottom_right, 36, thickness=3)
                cv2.putText(photo, "Figure 1", (260, 360), cv2.FONT_HERSHEY_SIMPLEX, 0.9, 46, 2)

                self.assertIsNone(detect_page(photo))

    def test_crops_to_the_page_edges_around_a_printed_box(self):
        photo = np.full((440, 720), 70, dtype=np.uint8)
        corners = np.array([[110, 55], [600, 60], [603, 395], [104, 400]], dtype=np.int32)
        cv2.fillConvexPoly(photo, corners, 209)
        cv2.rectangle(photo, (130, 80), (580, 375), 36, thickness=3)
        cv2.putText(photo, "Figure 1", (260, 360), cv2.FONT_HERSHEY_SIMPLEX, 0.9, 46, 2)

        detected = detect_page(photo)
        self.assertIsNotNone(detected)
        self.assertLess(np.max(np.linalg.norm(detected - corners, axis=1)), 5)

    def test_crops_a_notebook_page_next_to_a_spiral_binding(self):
        photo = np.full((600, 800), 58, dtype=np.uint8)
        for x in range(0, 800, 28):
            cv2.line(photo, (x, 0), (x + 130, 600), 103, 7)
        nearby_surface = np.array([[0, 342], [180, 311], [206, 599], [0, 599]], dtype=np.int32)
        facing_page = np.array([[169, 458], [744, 475], [768, 599], [180, 599]], dtype=np.int32)
        cv2.fillConvexPoly(photo, nearby_surface, 157)
        cv2.fillConvexPoly(photo, facing_page, 174)
        corners = np.array([[158, 129], [737, 91], [744, 481], [169, 463]], dtype=np.int32)
        cv2.fillConvexPoly(photo, corners, 196)
        left, right = corners[3], corners[2]
        slope = (right[1] - left[1]) / (right[0] - left[0])
        for x in range(190, 730, 20):
            y = left[1] + round((x - left[0]) * slope)
            cv2.ellipse(photo, (x, y + 3), (3, 10), -9, 0, 360, 35, 2)
        for x in range(198, 721, 27):
            cv2.line(photo, (x, 140), (x + 13, 455), 172, 1)
        for y in range(181, 443, 45):
            cv2.putText(photo, "NOTE 1234", (245, y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, 53, 2)

        result = detect_page(cv2.resize(photo, (1200, 900)))
        self.assertIsNotNone(result)
        self.assertLess(np.max(np.linalg.norm(result - corners * 1.5, axis=1)), 12)

    def test_crops_at_the_spiral_when_the_blank_facing_page_extends_out_of_frame(self):
        for slant, gap in ((7, 15), (38, 24)):
            photo, expected = spiral_notebook_photo(slant, gap)
            width, height = photo.shape[::-1]
            for turns in range(4):
                with self.subTest(slant=slant, turns=turns):
                    detected = detect_page(np.ascontiguousarray(np.rot90(photo, turns)))
                    self.assertIsNotNone(detected)
                    distances = np.linalg.norm(detected[:, None] - expected, axis=2)
                    self.assertLess(np.max(distances.min(axis=1)), 14)
                expected = np.column_stack([expected[:, 1], width - 1 - expected[:, 0]])
                width, height = height, width

    def test_crops_a_spiral_page_close_to_the_bottom_of_the_photo(self):
        photo, corners = spiral_notebook_photo(7, 15)

        detected = detect_page(photo[:865])

        self.assertIsNotNone(detected)
        self.assertLess(np.max(np.linalg.norm(detected - corners, axis=1)), 14)

    def test_preserves_writing_on_the_other_side_of_the_spiral(self):
        photo, _ = spiral_notebook_photo(7, 15)
        for y in range(290, 800, 29):
            cv2.putText(photo, "Study notes", (5, y), cv2.FONT_HERSHEY_SIMPLEX, 0.65, 48, 2)

        result = scan_page(cv2.cvtColor(photo, cv2.COLOR_GRAY2BGR))
        self.assertIsNone(result.corners)
        self.assertIsNotNone(result.suggested_corners)

    def test_traces_the_complete_sheet_from_a_spiral_binding(self):
        photo, corners = open_notebook_photo()
        for angle in (0, -10, 10):
            with self.subTest(angle=angle):
                height, width = photo.shape
                transform = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1)
                rotated = cv2.warpAffine(photo, transform, (width, height), borderMode=cv2.BORDER_REPLICATE)
                expected = cv2.transform(corners.astype(np.float32)[None], transform)[0]

                detected = find_page_by_binding(rotated)

                self.assertIsNotNone(detected)
                self.assertLess(np.max(np.linalg.norm(detected - expected, axis=1)), 21)

    def test_binding_does_not_choose_between_two_complete_sheets(self):
        photo, _ = open_notebook_photo(facing_margin=42)

        self.assertIsNone(find_page_by_binding(photo))

    def test_crops_a_colored_note_with_faint_grayscale_edges(self):
        photo, corners = colored_note_photo()
        self.assertIsNone(detect_page(cv2.cvtColor(photo, cv2.COLOR_BGR2GRAY)))

        result = scan_page(photo)
        self.assertIsNotNone(result.corners)
        self.assertLess(np.max(np.linalg.norm(result.corners - corners, axis=1)), 6)

    def test_preserves_two_colored_notes_in_one_photo(self):
        photo, _ = colored_note_photo()
        second_note = np.array([[450, 101], [768, 106], [772, 541], [446, 526]], dtype=np.int32)
        for color in ((104, 198, 133), (178, 139, 227)):
            with self.subTest(color=color):
                sample = photo.copy()
                cv2.fillConvexPoly(sample, second_note, color)
                self.assertIsNone(scan_page(sample).corners)
