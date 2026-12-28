from django import template


register = template.Library()


@register.filter
def money(cents):
    try:
        amount = int(cents)
    except (TypeError, ValueError):
        return "0.00"
    sign = "-" if amount < 0 else ""
    amount = abs(amount)
    return f"{sign}{amount // 100}.{amount % 100:02d}"
