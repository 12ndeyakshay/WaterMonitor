"""
Reads a CSV or Excel file and saves its rows as readings.

The steps are:
1. read_file      - turn the file into a table and check its headers
2. build_reading  - check one row and turn it into a Reading (not saved yet)
3. import_file    - check every row, then save all of them or none of them
"""

import zipfile
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

import pandas as pd
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from alerts.services import create_alerts
from core.audit import record
from core.models import AuditLog
from stations.models import Site

from .models import Reading, RefusedDuplicate, UploadHistory, update_last_data_received

REQUIRED_COLUMNS = ["site_code", "date", "time"]
ALL_COLUMNS = [*REQUIRED_COLUMNS, *Reading.PARAMETER_FIELDS]

MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB
MAX_UNZIPPED_SIZE = 100 * 1024 * 1024  # 100 MB
MAX_ROWS = 10_000
MAX_SAVED_ERRORS = 1_000

# Day comes before month, as is usual in India.
DATE_FORMATS = ["%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"]
TIME_FORMATS = ["%H:%M", "%H:%M:%S", "%I:%M %p"]

# Cells with one of these texts mean "not measured".
MISSING_VALUES = {"", "-", "na", "n/a", "nan", "null", "none"}


class FileError(Exception):
    """The file as a whole cannot be used. The message is shown to the user."""


# --- Step 1: the file --------------------------------------------------------


def read_file(uploaded_file):
    """Return the file as a pandas table with checked, lower-case headers."""
    if uploaded_file.name.lower().endswith(".xlsx"):
        table = read_excel(uploaded_file)
    else:
        table = read_csv(uploaded_file)

    table.columns = [str(column).strip().lower() for column in table.columns]
    check_headers(list(table.columns))
    if len(table) > MAX_ROWS:
        raise FileError(f"The file has more than {MAX_ROWS:,} rows. Please split it.")
    return table


def read_csv(uploaded_file):
    try:
        table = pd.read_csv(
            uploaded_file,
            dtype=str,  # Keep the text as typed; we convert it ourselves.
            keep_default_na=False,
            skip_blank_lines=False,  # Keeps our row numbers correct.
            encoding="utf-8-sig",
            nrows=MAX_ROWS + 1,
        )
    except UnicodeDecodeError as error:
        raise FileError('Please save the file as "CSV UTF-8" and try again.') from error
    except (pd.errors.ParserError, pd.errors.EmptyDataError, ValueError) as error:
        raise FileError(
            "This is not a valid CSV file. It may be empty, or some rows may have "
            "more values than there are headers."
        ) from error
    if not isinstance(table.index, pd.RangeIndex):
        # pandas shifts the columns when every row has an extra value.
        raise FileError("The rows have more values than there are headers.")
    return table


def read_excel(uploaded_file):
    try:
        # An .xlsx file is a zip. Refuse tiny files that unpack to huge ones.
        with zipfile.ZipFile(uploaded_file) as archive:
            size = sum(item.file_size for item in archive.infolist())
        if size > MAX_UNZIPPED_SIZE:
            raise FileError("This Excel file is too large when unpacked.")
        uploaded_file.seek(0)
        return pd.read_excel(
            uploaded_file,
            sheet_name=0,
            dtype=object,  # Keeps real Excel dates and times.
            keep_default_na=False,
            nrows=MAX_ROWS + 1,
            engine="openpyxl",
        )
    except FileError:
        raise
    except Exception as error:
        # A damaged workbook can fail in many different ways inside openpyxl.
        raise FileError("This Excel file is damaged or is not a real .xlsx file.") from error


def check_headers(columns):
    missing = [name for name in REQUIRED_COLUMNS if name not in columns]
    unknown = [name for name in columns if name not in ALL_COLUMNS]
    if missing:
        raise FileError(f"Missing columns: {', '.join(missing)}. Row 1 must hold the headers.")
    if unknown:
        raise FileError(f"Unknown columns: {', '.join(unknown[:10])}. Please use the template.")
    if len(set(columns)) != len(columns):
        raise FileError("The same column appears more than once.")
    if not set(columns) & set(Reading.PARAMETER_FIELDS):
        raise FileError("The file needs at least one parameter column, such as ph or bod.")


# --- Step 2: one row ---------------------------------------------------------


def is_missing(value):
    return bool(pd.isna(value)) or str(value).strip().lower() in MISSING_VALUES


def parse_date(value):
    if isinstance(value, datetime):  # A real Excel date
        return value.date()
    if isinstance(value, date):
        return value
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(str(value).strip(), date_format).date()
        except ValueError:
            pass
    raise ValueError("Use a real date such as 2026-01-31 or 31-01-2026.")


def parse_time(value):
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, time):  # A real Excel time
        return value
    for time_format in TIME_FORMATS:
        try:
            return datetime.strptime(str(value).strip(), time_format).time()
        except ValueError:
            pass
    raise ValueError("Use a 24-hour time such as 09:30 or 18:45.")


def parse_number(value, decimal_places):
    """Return the number rounded to what its database column can store."""
    try:
        number = Decimal(str(value).strip())
        if number.is_finite():
            # Adding 0 turns "-0.00" into a plain zero.
            return round(number, decimal_places) + 0
    except InvalidOperation:
        pass
    raise ValueError("This is not a valid number.")


def build_reading(row, sites):
    """
    Check one row. Return (reading, errors), where errors is a list of
    (column, message). The reading is None when there are errors.
    """
    errors = []
    parsed = {}

    for column, parse in [("date", parse_date), ("time", parse_time)]:
        if is_missing(row[column]):
            errors.append((column, "This value is required."))
            continue
        try:
            parsed[column] = parse(row[column])
        except ValueError as error:
            errors.append((column, str(error)))

    site = None
    if is_missing(row["site_code"]):
        errors.append(("site_code", "This value is required."))
    else:
        site = sites.get(str(row["site_code"]).strip().upper())
        if site is None:
            errors.append(("site_code", "No such site, or it is not assigned to you."))
        elif not site.is_active:
            errors.append(("site_code", "This site is not active."))

    reading = Reading(site=site)
    for name in Reading.PARAMETER_FIELDS:
        value = row.get(name)
        if name not in row or is_missing(value):
            continue
        try:
            places = Reading._meta.get_field(name).decimal_places
            setattr(reading, name, parse_number(value, places))
        except ValueError as error:
            errors.append((name, str(error)))

    # The same rules as the "Add reading" form, in two parts. The number limits
    # are always checked, so one upload shows every problem in the row.
    try:
        reading.clean_fields(exclude=["site", "created_by", "reading_at"])
    except ValidationError as error:
        errors += list_problems(error)
    if errors:
        return None, errors

    reading.reading_at = timezone.make_aware(
        datetime.combine(parsed["date"], parsed["time"])
    )
    try:
        reading.clean()
    except ValidationError as error:
        return None, list_problems(error)
    return reading, []


def list_problems(error):
    """Turn Django's ValidationError into a list of (column, message)."""
    if not hasattr(error, "error_dict"):
        return [("", message) for message in error.messages]
    return [
        ("date" if field == "reading_at" else field, message)
        for field, messages in error.message_dict.items()
        for message in messages
    ]


# --- Step 3: the whole file --------------------------------------------------


def find_duplicates(readings):
    """
    Look for repeats inside the file and against saved readings.

    "readings" is a list of (row number, reading). Returns
    {row number: message}.
    """
    if not readings:
        return {}
    times = [reading.reading_at for _, reading in readings]
    already_saved = set(
        Reading.objects.filter(
            site_id__in={reading.site_id for _, reading in readings},
            reading_at__range=(min(times), max(times)),
        ).values_list("site_id", "reading_at")
    )
    messages = {}
    first_rows = {}
    for number, reading in readings:
        key = (reading.site_id, reading.reading_at)
        if key in already_saved:
            messages[number] = "A reading for this site and time is already saved."
        elif key in first_rows:
            messages[number] = f"Same site and time as row {first_rows[key]}."
        else:
            first_rows[key] = number
    return messages


def import_file(uploaded_file, user):
    """
    Import a file and return its UploadHistory.

    Raises FileError when the file cannot be read at all.
    """
    table = read_file(uploaded_file)
    sites = {site.code: site for site in Site.objects.visible_to(user)}

    rows = {}
    readings = []
    errors = []
    # Row 1 holds the headers, so the data starts at row 2, as in Excel.
    for number, row in enumerate(table.to_dict("records"), start=2):
        if all(is_missing(value) for value in row.values()):
            continue  # An empty line
        rows[number] = row
        reading, problems = build_reading(row, sites)
        errors += [(number, column, message) for column, message in problems]
        if reading:
            reading.created_by = user
            readings.append((number, reading))

    if not rows:
        raise FileError("The file has headers but no data.")

    duplicates = find_duplicates(readings)
    for number, message in duplicates.items():
        errors.append((number, "", message))
    errors.sort(key=lambda error: error[0])

    upload = UploadHistory(
        file_name=uploaded_file.name[:255], total_rows=len(rows), uploaded_by=user
    )
    if errors:
        upload.status = UploadHistory.Status.REJECTED
        upload.failed_rows = len({number for number, _, _ in errors})
        upload.errors = [
            {
                "row": number,
                "column": column,
                "value": str(rows[number].get(column, ""))[:100],
                "message": message,
            }
            for number, column, message in errors[:MAX_SAVED_ERRORS]
        ]
        with transaction.atomic():
            upload.save()
            # Counted in the reports, see RefusedDuplicate.
            RefusedDuplicate.objects.bulk_create(
                [
                    RefusedDuplicate(site=reading.site, reading_at=reading.reading_at)
                    for number, reading in readings
                    if number in duplicates
                ],
                batch_size=500,
            )
        return upload

    try:
        # All or nothing: if anything fails in here, none of it is saved.
        with transaction.atomic():
            Reading.objects.bulk_create(
                [reading for _, reading in readings], batch_size=500
            )
            update_last_data_received({reading.site_id for _, reading in readings})
            # Not a database column: only used for the message after uploading.
            upload.alerts_opened = create_alerts([reading for _, reading in readings])
            upload.status = UploadHistory.Status.IMPORTED
            upload.imported_rows = len(readings)
            upload.save()
            record(
                user,
                AuditLog.Action.CREATE,
                upload,
                {"Readings imported": ["", str(len(readings))]},
            )
    except IntegrityError as error:
        raise FileError(
            "Someone else saved some of these readings just now. Nothing was "
            "imported. Please upload the file again to see which ones."
        ) from error
    return upload
