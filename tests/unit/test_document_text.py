from __future__ import annotations

import io
import zipfile

import pytest

from apps.assistant.document_text import DocumentError, extract_document


def test_utf8_arabic_text_is_preserved() -> None:
    doc = extract_document("notes.txt", "باسل المالك\nسطر ثانٍ".encode())
    assert doc.kind == "text"
    assert "باسل المالك" in doc.text
    assert "سطر ثانٍ" in doc.text


def test_cp1256_arabic_fallback() -> None:
    doc = extract_document("notes.txt", "مرحبا باسل".encode("cp1256"))
    assert "مرحبا باسل" in doc.text


def test_csv_preserves_row_order() -> None:
    doc = extract_document("data.csv", "name,age\nباسل,30\nسارة,25\n".encode())
    assert doc.kind == "csv"
    assert doc.text.splitlines()[0] == "name | age"
    assert "باسل | 30" in doc.text


def test_binary_and_unsupported_files_fail_clearly() -> None:
    with pytest.raises(DocumentError, match="بيانات ثنائية"):
        extract_document("notes.txt", b"\x00\x01\x02")
    with pytest.raises(DocumentError, match="غير مدعومة"):
        extract_document("payload.exe", b"MZ")


def test_docx_preserves_paragraph_and_table_order() -> None:
    from docx import Document

    document = Document()
    document.add_paragraph("أول فقرة")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "الاسم"
    table.cell(0, 1).text = "العمر"
    table.cell(1, 0).text = "باسل"
    table.cell(1, 1).text = "30"
    document.add_paragraph("آخر فقرة")
    buffer = io.BytesIO()
    document.save(buffer)

    doc = extract_document("report.docx", buffer.getvalue())
    assert doc.kind == "docx"
    assert doc.text.index("أول فقرة") < doc.text.index("الاسم | العمر")
    assert doc.text.index("الاسم | العمر") < doc.text.index("آخر فقرة")


def _xlsx_bytes() -> bytes:
    content_types = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
</Types>"""
    workbook = """<?xml version="1.0" encoding="UTF-8"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="البيانات" sheetId="1" r:id="rId1"/></sheets>
</workbook>"""
    rels = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>"""
    shared = """<?xml version="1.0" encoding="UTF-8"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="2">
<si><t>الاسم</t></si><si><t>باسل</t></si>
</sst>"""
    sheet = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<sheetData>
<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>العمر</t></is></c></row>
<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>30</v></c></row>
</sheetData>
</worksheet>"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", rels)
        archive.writestr("xl/sharedStrings.xml", shared)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
    return buffer.getvalue()


def test_xlsx_parses_ooxml_without_spreadsheet_engine() -> None:
    doc = extract_document("data.xlsx", _xlsx_bytes())
    assert doc.kind == "xlsx"
    assert "[ورقة: البيانات]" in doc.text
    assert "الاسم | العمر" in doc.text
    assert "باسل | 30" in doc.text


def test_large_text_is_split_in_order() -> None:
    lines = [f"سطر رقم {index}" for index in range(5000)]
    doc = extract_document("large.txt", "\n".join(lines).encode())
    assert len(doc.parts) > 1
    assert "سطر رقم 0" in doc.parts[0]
    assert "سطر رقم 4999" in doc.parts[-1]
    rendered = doc.model_text()
    assert "[الجزء 1/" in rendered
    assert f"[الجزء {len(doc.parts)}/{len(doc.parts)}]" in rendered


def test_invalid_pdf_fails_clearly() -> None:
    with pytest.raises(DocumentError, match="ترويسة PDF"):
        extract_document("bad.pdf", b"not a pdf")
