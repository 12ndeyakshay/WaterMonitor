"""Helpers for files that users download."""

import csv
from decimal import Decimal, InvalidOperation

from django.http import HttpResponse


def safe_cell(value):
    """
    Stop spreadsheet programs from running text as a formula.

    Text starting with = + - or @ could be a harmful formula typed by somebody
    else. A leading apostrophe makes it plain text. Numbers are left alone.
    """
    text = str(value)
    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        try:
            Decimal(text)
        except InvalidOperation:
            return f"'{text}"
    return text


def csv_response(file_name, headers, rows):
    """Return a CSV download."""
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    # This invisible mark, once at the start, helps Excel show ° and ³.
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(headers)
    writer.writerows([safe_cell(value) for value in row] for row in rows)
    return response
