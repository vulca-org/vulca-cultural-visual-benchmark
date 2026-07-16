import unittest

from scripts.validate_release import validate_release


class ReleaseValidationTest(unittest.TestCase):
    def test_v2_1_release(self) -> None:
        stats = validate_release()
        self.assertEqual(stats["records"], 7236)
        self.assertEqual(stats["unique_covered_dimensions"], 236)
        self.assertEqual(stats["rights_rows"], 7236)
        self.assertEqual(stats["redistributed_image_files"], 0)
        self.assertEqual(
            stats["optional_descriptive_field_missing_keys"],
            {"medium": 27, "art_style": 27, "art_genre": 27},
        )


if __name__ == "__main__":
    unittest.main()
