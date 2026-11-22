from io import BytesIO

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


def create_document(title: str, note: str):
    doc = Document()
    doc.core_properties.title = title
    doc.core_properties.author = "Opole Dev Agents"
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin = section.bottom_margin = Cm(2.3)
    section.left_margin = section.right_margin = Cm(2.25)

    for name, size in (("Normal", 11), ("Title", 25), ("Heading 1", 13)):
        style = doc.styles[name]
        style.font.name = "Arial"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor(0, 0, 0)
        properties = style.element.get_or_add_pPr()
        border = properties.find(qn("w:pBdr"))
        if border is not None:
            properties.remove(border)
    doc.styles["Normal"].paragraph_format.space_after = Pt(8)
    doc.styles["Heading 1"].paragraph_format.space_before = Pt(12)
    doc.styles["Heading 1"].paragraph_format.space_after = Pt(5)
    doc.add_paragraph(title, style="Title")
    doc.add_paragraph(note)
    return doc


def document_bytes(doc) -> bytes:
    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
