from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.audit.views import changed_fields_summary, is_discount_reason_entry


class AuditViewHelpersTests(SimpleTestCase):
    def test_changed_fields_summary_returns_key_business_fields(self):
        entry = SimpleNamespace(
            old_values={"status": "pending", "comment": "old", "unused_field": 1},
            new_values={"status": "in_progress", "comment": "new"},
        )
        out = changed_fields_summary(entry)
        self.assertEqual(out, ["Комментарий", "Статус"])

    def test_changed_fields_summary_empty_when_no_interesting_fields(self):
        entry = SimpleNamespace(
            old_values={"foo": 1},
            new_values={"bar": 2},
        )
        self.assertEqual(changed_fields_summary(entry), [])

    def test_is_discount_reason_entry_detects_marker(self):
        entry = SimpleNamespace(comment="DISCOUNT_REASON: test")
        self.assertTrue(is_discount_reason_entry(entry))

    def test_is_discount_reason_entry_false_without_marker(self):
        entry = SimpleNamespace(comment="Обычный комментарий")
        self.assertFalse(is_discount_reason_entry(entry))
