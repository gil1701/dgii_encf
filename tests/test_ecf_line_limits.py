import unittest
from pathlib import Path
from xml.etree import ElementTree

from dgii_encf.dgii_encf.doctype.ecf_document.ecf_line_limits import (
    ecf_xml_line_limit,
    ecf_ri_line_limit,
    effective_ecf_line_limit,
    validate_ecf_line_count,
)


class ECFLineLimitTests(unittest.TestCase):
    def test_xml_schema_item_max_occurs_matches_the_configured_limit_map(self):
        schema_dir = (
            Path(__file__).resolve().parents[1]
            / "dgii_encf"
            / "dgii_encf"
            / "doctype"
            / "ecf_document"
            / "schemas"
        )
        namespace = "{http://www.w3.org/2001/XMLSchema}"
        for ecf_type, expected_limit in (
            ("31", 1000),
            ("32", 1000),
            ("33", 10000),
            ("34", 10000),
            ("41", 1000),
            ("43", 1000),
            ("44", 1000),
            ("45", 1000),
            ("46", 1000),
            ("47", 1000),
        ):
            with self.subTest(ecf_type=ecf_type):
                schema_path = schema_dir / f"e-CF {ecf_type} v.1.0.xsd"
                root = ElementTree.parse(schema_path).getroot()
                item = root.find(f".//{namespace}element[@name='Item']")
                self.assertIsNotNone(item)
                self.assertEqual(int(item.attrib["maxOccurs"]), expected_limit)
                self.assertEqual(ecf_xml_line_limit(ecf_type), expected_limit)
    def test_ri_limit_has_the_documented_small_consumer_exception(self):
        self.assertEqual(ecf_ri_line_limit("31", "100.00"), 1000)
        self.assertEqual(ecf_ri_line_limit("32", "249999.99"), 10000)
        self.assertEqual(ecf_ri_line_limit("32", "250000.00"), 1000)
        self.assertEqual(ecf_ri_line_limit("34", "100.00"), 1000)

    def test_effective_generation_limit_is_the_stricter_xml_schema_or_ri_limit(self):
        self.assertEqual(ecf_xml_line_limit("32"), 1000)
        self.assertEqual(ecf_xml_line_limit("33"), 10000)
        self.assertEqual(effective_ecf_line_limit("32", "249999.99"), 1000)
        self.assertEqual(effective_ecf_line_limit("33", "100.00"), 1000)

    def test_line_count_validation_enforces_each_effective_boundary(self):
        validate_ecf_line_count("31", "100.00", 1000)
        validate_ecf_line_count("32", "249999.99", 1000)
        with self.assertRaisesRegex(ValueError, "límite efectivo de 1000"):
            validate_ecf_line_count("33", "100.00", 1001)
        # The RI can represent 10,000 small e-CF 32 lines; the installed XML XSD still caps generation at 1,000.
        validate_ecf_line_count("32", "249999.99", 1001)
        with self.assertRaisesRegex(ValueError, "límite efectivo de 1000"):
            validate_ecf_line_count(
                "32", "249999.99", 1001, enforce_xml_schema_limit=True
            )
        with self.assertRaisesRegex(ValueError, "límite efectivo de 1000"):
            validate_ecf_line_count("32", "250000.00", 1001)


if __name__ == "__main__":
    unittest.main()