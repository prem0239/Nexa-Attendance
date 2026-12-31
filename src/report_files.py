"""In-memory attendance exports and a strictly bounded roster workbook reader."""

import csv
import re
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ROSTER_COLUMNS = ("Name", "Enrollment number")


def enrollment_number(value):
    number = str(value).strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9./_-]{0,39}", number):
        raise ValueError(
            "Use 1–40 letters or digits, with optional dots, slashes, hyphens or underscores."
        )
    return number


def _clean(value):
    if isinstance(value, str):
        return " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", value).split())
    return value


def _csv_cell(value):
    value = _clean(value)
    if isinstance(value, str) and value.lstrip("\ufeff \u200b").startswith(
        ("=", "+", "-", "@", "＝", "＋", "－", "＠")
    ):
        return "'" + value
    return value


def csv_bytes(rows):
    stream = StringIO(newline="")
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
    writer.writerow(rows[0].keys())
    for row in rows:
        writer.writerow(_csv_cell(row[k]) for k in rows[0])
    return stream.getvalue().encode("utf-8-sig")


def workbook(sheets):
    """Tables are (title, columns, rows). Force all text to literal Excel cells."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    out = BytesIO()
    book = Workbook(write_only=True)
    ink = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
    fill = PatternFill("solid", fgColor="155B61")
    widths = {
        "Name": 34,
        "Subject": 36,
        "Student": 36,
        "Enrollment": 23,
        "Account": 40,
        "Period": 33,
        "Scope": 65,
        "Registration code": 42,
        "Enrollment number": 28,
        "Expires (IST)": 28,
    }
    for title, columns, rows in sheets:
        tab = book.create_sheet(title)
        tab.freeze_panes = "A2"
        tab.sheet_view.showGridLines = False
        tab.row_dimensions[1].height = 24
        heads = []
        for index, name in enumerate(columns, 1):
            col = tab.column_dimensions[get_column_letter(index)]
            col.width = widths.get(name, max(len(name) + 4, 15))
            if name in ("Enrollment number", "Enrollment"):
                col.number_format = "@"
            cell = WriteOnlyCell(tab, name)
            cell.font, cell.fill = ink, fill
            heads.append(cell)
        tab.append(heads)
        for item in rows:
            cells = []
            for field in columns:
                val = _clean(item[field])
                cell = WriteOnlyCell(tab, val)
                if isinstance(val, str):
                    cell.data_type = "s"
                cells.append(cell)
            tab.append(cells)
        if rows:
            tab.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{len(rows) + 1}"
    book.save(out)
    return out.getvalue()


def read_roster(data):
    """Read only two text columns. Don't resolve formulas, links or embedded files."""
    from openpyxl import load_workbook

    if len(data) > 1_048_576:
        raise ValueError("The workbook must be 1 MB or smaller.")
    try:
        with ZipFile(BytesIO(data)) as archive:
            names = archive.namelist()
            if (
                len(names) > 80
                or len(set(names)) != len(names)
                or sum(i.file_size for i in archive.infolist()) > 5_000_000
                or any(n.endswith(".bin") or "externalLinks/" in n for n in names)
            ):
                raise ValueError
        book = load_workbook(
            BytesIO(data), read_only=True, data_only=False, keep_links=False
        )
    except Exception as exc:
        raise ValueError(
            "Upload a small, unprotected .xlsx file made from the template."
        ) from exc
    try:
        if len(book.worksheets) != 1:
            raise ValueError("Keep one worksheet with the two template columns.")
        table = book.worksheets[0]
        table.reset_dimensions()
        rows = table.iter_rows(max_row=302, max_col=3)
        head = next(rows, ())
        if tuple(c.value for c in head) != (*ROSTER_COLUMNS, None):
            raise ValueError("Use the original Name and Enrollment number headers.")
        students = []
        numbers = set()
        for i, row in enumerate(rows, start=2):
            if i > 301:
                raise ValueError("Use at most 300 rows in one import.")
            if all(c.value is None for c in row):
                continue
            name, num, extra = row
            if any(c.data_type in ("f", "e") for c in row) or extra.value is not None:
                raise ValueError(
                    f"Row {i} needs only a name and enrollment number, without formulas."
                )
            if (
                not isinstance(name.value, str)
                or not 1 <= len(_clean(name.value)) <= 100
            ):
                raise ValueError(f"Enter a name of up to 100 characters in row {i}.")
            if not isinstance(num.value, str):
                raise ValueError(
                    f"Use text for the enrollment number in row {i} to preserve leading zeros."
                )
            try:
                number = enrollment_number(num.value)
            except ValueError as exc:
                raise ValueError(
                    f"Check the enrollment number in row {i}. {exc}"
                ) from exc
            if number in numbers:
                raise ValueError(f"Row {i} repeats an enrollment number.")
            numbers.add(number)
            students.append({"Name": _clean(name.value), "Enrollment number": number})
        if not students:
            raise ValueError("Add at least one student below the headers.")
        return students
    finally:
        book.close()


def pdf_bytes(rows, title, owner, period, target, scope=""):
    """Landscape register with repeating headings and wrapped, literal cell text."""
    import reportlab
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    for label, file in (("Nexa", "Vera.ttf"), ("NexaBold", "VeraBd.ttf")):
        if label not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(
                TTFont(label, str(Path(reportlab.__file__).parent / "fonts" / file))
            )
    support = pdfmetrics.getFont("Nexa").face.charWidths
    out = BytesIO()
    width, height = landscape(A4)
    page = Canvas(out, pagesize=(width, height))
    page.setTitle(f"NexaAttend - {title}")
    page.setAuthor("NexaAttend")
    margin, usable = 33, width - 66
    ink, teal, grey = "#152743", "#006D66", "#4F627C"
    weights = {
        "Subject": 2.8,
        "Student": 2.8,
        "Enrollment": 1.9,
        "Date (IST)": 1.5,
        "Period": 1.6,
        "Time": 1.2,
        "Status": 1.3,
        "Needed": 1.45,
        "Attended": 1.15,
    }
    sizes = [weights.get(c, 1) for c in rows[0]]
    widths = [usable * w / sum(sizes) for w in sizes]

    def label(x, y, value, font="Nexa", size=9, color=ink):
        page.setFillColor(HexColor(color))
        page.setFont(font, size)
        page.drawString(x, y, value)

    def safe_text(value):
        # Preserve ID and code even for scripts outside the embedded typeface.
        return re.sub(
            r"\?{2,}",
            "?",
            "".join(ch if ord(ch) in support else "?" for ch in str(_clean(value))),
        )

    def heading():
        label(margin, height - 39, "NexaAttend", "NexaBold", 15, teal)
        label(margin, height - 68, title, "NexaBold", 20)
        subtitle = safe_text(owner + (f"   /   {scope}" if scope else ""))
        if pdfmetrics.stringWidth(subtitle, "Nexa", 9) > usable:
            subtitle = simpleSplit(subtitle, "Nexa", 9, usable - 30)[0][:115] + "..."
        label(margin, height - 88, subtitle, "Nexa", 9, grey)
        label(width - 275, height - 40, period, "NexaBold", 10)
        label(
            width - 275,
            height - 60,
            f"Target {target}%   /   Late counts as attended",
            "Nexa",
            9,
            grey,
        )
        page.setFillColor(HexColor(ink))
        page.roundRect(margin, height - 129, usable, 26, 4, fill=1, stroke=0)
        x = margin
        for col, size in zip(rows[0], widths):
            label(x + 5, height - 120, col, "NexaBold", 8, "#FFFFFF")
            x += size
        page.setStrokeColor(HexColor("#CDDCEB"))
        page.line(margin, 42, width - margin, 42)
        label(
            margin,
            25,
            "Saved attendance only    /    IST    /    Use Excel or CSV for text shown as ?",
            "Nexa",
            8,
            grey,
        )
        label(width - 102, 25, f"Page {page.getPageNumber()}", "NexaBold", 8, grey)
        return height - 130

    y = heading()
    for index, row in enumerate(rows):
        lines = []
        for key, size in zip(rows[0], widths):
            value = safe_text(row[key])
            # Split long identifiers that contain no word boundaries.
            words = []
            for word in value.split():
                while pdfmetrics.stringWidth(word, "Nexa", 8) > size - 11:
                    take = max(
                        1,
                        int(
                            len(word)
                            * (size - 11)
                            / pdfmetrics.stringWidth(word, "Nexa", 8)
                        ),
                    )
                    while (
                        take > 1
                        and pdfmetrics.stringWidth(word[:take], "Nexa", 8) > size - 11
                    ):
                        take -= 1
                    words.append(word[:take])
                    word = word[take:]
                words.append(word)
            wrapped = simpleSplit(" ".join(words), "Nexa", 8, size - 10) or ["-"]
            lines.append(wrapped[:7] + ["..."] if len(wrapped) > 8 else wrapped)
        block = 10 * max(map(len, lines)) + 12
        if y - block < 51:
            page.showPage()
            y = heading()
        if index % 2 == 0:
            page.setFillColor(HexColor("#EFF5F8"))
            page.rect(margin, y - block, usable, block, fill=1, stroke=0)
        x = margin
        for col, size in zip(lines, widths):
            for i, line in enumerate(col):
                label(x + 5, y - 14 - 10 * i, line, "Nexa", 8)
            x += size
        y -= block
    page.save()
    return out.getvalue()
