# -*- coding: utf-8 -*-
"""Extrae la estructura completa del docx de planificación para entender el formato."""
import sys
from docx import Document
from docx.document import Document as _Doc
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

PATH = r"Planificación por unidad LENGUA OCT-DIC 7 Y 8 - con Docente.docx"


def iter_block_items(parent):
    if isinstance(parent, _Doc):
        parent_elm = parent.element.body
    elif isinstance(parent, _Cell):
        parent_elm = parent._tc
    else:
        raise ValueError("bad parent")
    for child in parent_elm.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, parent)
        elif isinstance(child, CT_Tbl):
            yield Table(child, parent)


def dump_cell(cell, indent):
    pad = "  " * indent
    for item in iter_block_items(cell):
        if isinstance(item, Paragraph):
            t = item.text.strip()
            if t:
                print(f"{pad}P: {t}")
        else:
            print(f"{pad}TABLE (inner) rows={len(item.rows)}")
            dump_table(item, indent + 1)


def dump_table(table, indent):
    pad = "  " * indent
    for ri, row in enumerate(table.rows):
        cells = []
        seen = []
        for cell in row.cells:
            key = id(cell._tc)
            if key in seen:
                cells.append("<merged>")
            else:
                seen.append(key)
                cells.append(cell.text.replace("\n", " | ")[:160])
        print(f"{pad}R{ri}: {cells}")


doc = Document(PATH)
print("=== PARAGRAPHS (body order) ===")
for item in iter_block_items(doc):
    if isinstance(item, Paragraph):
        t = item.text.strip()
        style = item.style.name if item.style else ""
        if t:
            print(f"[{style}] {t}")
        else:
            print("[empty]")
    else:
        print(f"=== TABLE rows={len(item.rows)} cols={len(item.columns)} ===")
        dump_table(item, 0)
        print("=== END TABLE ===")
