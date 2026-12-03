from docx import Document
from openpyxl import Workbook

from app.workspace_indexer import _extract_text


def test_workspace_indexer_extracts_docx_paragraphs_and_tables(tmp_path):
    path = tmp_path / "brief.docx"
    doc = Document()
    doc.add_paragraph("BIXO marketing strategy")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Campaign"
    table.cell(0, 1).text = "Sales"
    doc.save(path)

    result = _extract_text(path)
    assert result is not None
    text, parser = result
    assert parser == "python_docx"
    assert "BIXO marketing strategy" in text
    assert "Campaign | Sales" in text


def test_workspace_indexer_extracts_xlsx_sheets(tmp_path):
    path = tmp_path / "sales.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Orders"
    sheet.append(["Product", "Quantity"])
    sheet.append(["Pen", 25])
    workbook.save(path)

    result = _extract_text(path)
    assert result is not None
    text, parser = result
    assert parser == "openpyxl"
    assert "[Sheet: Orders]" in text
    assert "Pen | 25" in text


def test_workspace_indexer_skips_sensitive_names(tmp_path):
    path = tmp_path / "api-token.txt"
    path.write_text("not indexed", encoding="utf-8")
    assert _extract_text(path) is None
