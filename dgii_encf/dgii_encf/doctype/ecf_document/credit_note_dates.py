from datetime import date, datetime


ITBIS_REFUND_DAYS = 30


def credit_note_elapsed_days(issue_date, reference_date):
    """Return calendar days from the modified e-CF to the credit note issue date."""
    issue = _parse_date(issue_date, "Fecha de emisión")
    reference = _parse_date(reference_date, "Fecha del e-CF modificado")
    difference = (issue - reference).days
    if difference < 0:
        raise ValueError("La fecha del e-CF modificado no puede ser posterior a la fecha de emisión.")
    return difference


def can_refund_itbis(issue_date, reference_date):
    """Whether ITBIS can be reversed within 30 calendar days of the modified e-CF."""
    return credit_note_elapsed_days(issue_date, reference_date) <= ITBIS_REFUND_DAYS


def credit_note_indicator(issue_date, reference_date):
    """Return the DGII credit-note ITBIS indicator for the same date rule."""
    return "0" if can_refund_itbis(issue_date, reference_date) else "1"


def _parse_date(value, label):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    for date_format in ("%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    raise ValueError(f"{label} no es una fecha válida.")