from django import template

from apps.audit import labels
from apps.audit.views import changed_fields_summary, is_discount_reason_entry

register = template.Library()


@register.filter(name="changed_fields_summary")
def changed_fields_summary_filter(entry):
    return changed_fields_summary(entry)


@register.filter(name="is_discount_reason_entry")
def is_discount_reason_entry_filter(entry):
    return is_discount_reason_entry(entry)


register.filter("table_label", labels.table_label)
register.filter("action_label", labels.action_label)
register.filter("comment_text", labels.comment_text)
