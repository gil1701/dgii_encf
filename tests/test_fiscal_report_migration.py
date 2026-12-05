import copy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import dgii_encf.dgii_fiscal_reports.migration as migration


class Record(dict):
    def as_dict(self):
        return dict(self)


class MigratedDocument(Record):
    def __init__(self, values, existing_targets):
        super().__init__(values)
        self.flags = SimpleNamespace(ignore_permissions=False)
        self.inserted_rows = []
        self.existing_targets = existing_targets

    def append(self, fieldname, values):
        self.inserted_rows.append(dict(values))

    def insert(self, ignore_permissions=False):
        self["rows"] = self.inserted_rows
        self["ignore_permissions"] = ignore_permissions
        self.existing_targets.add((self["doctype"], self["company"], self["fiscal_period"]))


class FiscalReportMigrationTests(unittest.TestCase):
    def test_legacy_reports_are_copied_once_to_independent_doctypes(self):
        old_rows = {
            "legacy-606": Record(
                source_doctype="Purchase Invoice", source_document="PI-001", expense_type="9", goods_amount="100.00"
            ),
            "legacy-607": Record(
                source_doctype="Sales Invoice", source_document="SI-001", income_type="1", amount="125.00"
            ),
        }
        old_docs = {
            "legacy-606": Record(
                report_type="606", company="COMPANY", fiscal_period="202612", currency="DOP",
                report_environment="TesteCF", generation_status="TXT generado", total_records=1,
                report_file="/private/files/legacy-606.TXT", rows=[old_rows["legacy-606"]],
            ),
            "legacy-607": Record(
                report_type="607", company="COMPANY", fiscal_period="202611", currency="DOP",
                report_environment="TesteCF", include_ecf_for_audit=1, generation_status="TXT generado",
                total_records=1, report_file="/private/files/legacy-607.TXT", rows=[old_rows["legacy-607"]],
            ),
        }
        references = [
            SimpleNamespace(
                name=name,
                report_type=doc["report_type"],
                company=doc["company"],
                fiscal_period=doc["fiscal_period"],
            )
            for name, doc in old_docs.items()
        ]
        existing_targets = set()
        migrated = []
        parent_fields = {
            "DGII Fiscal Report 606": {"company", "currency", "fiscal_period", "report_environment", "generation_status", "total_records", "ignored_sources", "ignored_unaccepted_ecf"},
            "DGII Fiscal Report 607": {"company", "currency", "fiscal_period", "report_environment", "include_ecf_for_audit", "generation_status", "total_records", "ignored_sources", "ignored_unaccepted_ecf", "consumer_summary_count", "consumer_summary_total", "consumer_summary_itbis", "consumer_summary_cash_amount", "consumer_summary_bank_amount", "consumer_summary_card_amount", "consumer_summary_credit_amount", "consumer_summary_gift_amount", "consumer_summary_barter_amount", "consumer_summary_other_payment_amount", "consumer_summary_unclassified_amount"},
        }
        line_fields = {
            "DGII Fiscal Report 606 Line": {"source_doctype", "source_document", "expense_type", "goods_amount"},
            "DGII Fiscal Report 607 Line": {"source_doctype", "source_document", "income_type", "amount"},
        }

        def db_exists(doctype, filters=None):
            if doctype == "DocType":
                return True
            return (doctype, filters["company"], filters["fiscal_period"]) in existing_targets

        def get_doc(doctype_or_values, name=None):
            if isinstance(doctype_or_values, str):
                return old_docs[name]
            result = MigratedDocument(doctype_or_values, existing_targets)
            migrated.append(result)
            return result

        fake_frappe = SimpleNamespace(
            db=SimpleNamespace(exists=Mock(side_effect=db_exists)),
            get_all=Mock(return_value=references),
            get_doc=Mock(side_effect=get_doc),
            get_meta=lambda doctype: SimpleNamespace(
                fields=[SimpleNamespace(fieldname=field) for field in parent_fields.get(doctype, line_fields.get(doctype, set()))]
            ),
        )
        original_docs = copy.deepcopy(old_docs)

        with patch.object(migration, "frappe", fake_frappe):
            first = migration.migrate_legacy_fiscal_reports()
            second = migration.migrate_legacy_fiscal_reports()

        self.assertEqual(first, {"migrated": 2, "already_present": 0, "unsupported": 0})
        self.assertEqual(second, {"migrated": 0, "already_present": 2, "unsupported": 0})
        self.assertEqual([doc["doctype"] for doc in migrated], ["DGII Fiscal Report 606", "DGII Fiscal Report 607"])
        self.assertTrue(all(doc["generation_status"] == "Borrador" for doc in migrated))
        self.assertTrue(all(doc.flags.ignore_validate for doc in migrated))
        self.assertTrue(all(doc["ignore_permissions"] for doc in migrated))
        self.assertTrue(all("report_file" not in doc for doc in migrated))
        self.assertEqual(migrated[0].inserted_rows, [{"source_doctype": "Purchase Invoice", "source_document": "PI-001", "expense_type": "9", "goods_amount": "100.00"}])
        self.assertEqual(migrated[1].inserted_rows, [{"source_doctype": "Sales Invoice", "source_document": "SI-001", "income_type": "1", "amount": "125.00"}])
        self.assertEqual(old_docs, original_docs)


if __name__ == "__main__":
    unittest.main()