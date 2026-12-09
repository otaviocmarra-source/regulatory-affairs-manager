from contextlib import closing
from dataclasses import asdict, dataclass
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import xlrd
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from pypdf import PdfReader

from regulatory import ocr

LIMIT = 25 * 1024 * 1024
LOCATIONS_LIMIT = 12_000
TEXT_LIMIT = 4_000_000

MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
    ".tif": "image/tiff", ".tiff": "image/tiff",
}
KINDS = ["CER", "IFU", "RMR", "Especificação técnica", "Dossiê técnico", "Rotulagem", "Certificado", "Outro"]
COMPARABLE_KINDS = KINDS[:5]
KINDS = KINDS + ["DDF", "BEP", "BER", "Relatório de biocompatibilidade", "Estabilidade", "Esterilização",
                 "Validação", "PMCF", "PMS", "Certificado de análise (CoA)", "Equivalência", "Fluxograma de fabricação",
                 "Exigência ANVISA", "Resposta a exigência", "Embalagem"]


@dataclass(frozen=True)
class Location:
    label: str
    text: str

    def as_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class Extraction:
    mime: str
    locations: tuple[Location, ...]
    notice: str


def pdf_locations(data, notices):
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("O PDF está protegido por senha. Envie uma cópia desbloqueada.")
    empty = 0
    ocr_pages = 0
    attempts = 0
    raster = None
    command = None
    try:
        for number, page in enumerate(reader.pages, 1):
            contents = page.get_contents()
            if contents is not None and len(contents.get_data()) > 12 * 1024 * 1024:
                notices.append(f"Página {number} acima do limite de leitura.")
                continue
            text = page.extract_text().strip()
            label = f"Página {number}"
            if not text and attempts < 20:
                if attempts == 0:
                    command, _ = ocr.configuration()
                attempts += 1
                if command:
                    try:
                        if raster is None:
                            raster = ocr.pypdfium2.PdfDocument(data)
                        text = ocr.pdf_page_text(data, number - 1, command, raster)
                    except ocr.pypdfium2.PdfiumError:
                        text = ""
                if text:
                    label += " · OCR"
                    ocr_pages += 1
            if text:
                yield Location(label, text)
            else:
                empty += 1
    finally:
        if raster is not None:
            raster.close()
        if ocr_pages:
            notices.append(f"OCR local aplicado em {ocr_pages} página(s). Confira a transcrição com a imagem original.")
        if empty:
            notices.append(f"{empty} página(s) sem texto legível. O OCR tenta até 20 páginas sem camada de texto por arquivo.")


def word_locations(data):
    document = Document(BytesIO(data))
    section = "Corpo do documento"
    paragraph_number = 0
    table_number = 0
    heading_styles = ("heading", "título", "titulo")
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            paragraph_number += 1
            text = block.text.strip()
            if not text:
                continue
            style = (block.style.name or "").lower() if block.style else ""
            if style.startswith(heading_styles):
                section = text[:150]
            yield Location(f"{section} · parágrafo {paragraph_number}", text)
        elif isinstance(block, Table):
            table_number += 1
            for row_number, row in enumerate(block.rows, 1):
                cells = dict.fromkeys((cell._tc, cell.text.strip()) for cell in row.cells)
                values = [value for _, value in cells if value]
                if values:
                    yield Location(f"{section} · tabela {table_number}, linha {row_number}", "\t".join(values))


def sheet_location(sheet, number, values):
    populated = [(i, str(value)) for i, value in enumerate(values, 1) if value is not None and str(value).strip()]
    if populated:
        first = f"{get_column_letter(populated[0][0])}{number}"
        last = f"{get_column_letter(populated[-1][0])}{number}"
        address = first if first == last else f"{first}:{last}"
        return Location(f"Aba {sheet} · {address}", "\t".join(text for _, text in populated))
    return None


def excel_locations(data, ext, notices):
    notices.append("A leitura usa os valores armazenados nas planilhas. Fórmulas sem valor salvo ficam vazias.")
    if ext == ".xlsx":
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
        try:
            for sheet in workbook.worksheets:
                # Some generators incorrectly declare the used range.
                sheet.reset_dimensions()
                for number, values in enumerate(sheet.iter_rows(values_only=True), 1):
                    location = sheet_location(sheet.title, number, values)
                    if location:
                        yield location
        finally:
            workbook.close()
    else:
        workbook = xlrd.open_workbook(file_contents=data, on_demand=True)
        try:
            for sheet in workbook.sheets():
                for number in range(sheet.nrows):
                    values = [
                        xlrd.xldate_as_datetime(cell.value, workbook.datemode)
                        if cell.ctype == xlrd.XL_CELL_DATE else cell.value
                        for cell in sheet.row(number)
                    ]
                    location = sheet_location(sheet.name, number + 1, values)
                    if location:
                        yield location
        finally:
            workbook.release_resources()


def extract(filename, data):
    ext = Path(filename).suffix.lower()
    if ext not in MIME:
        raise ValueError("Use PDF, Word (.docx), Excel (.xlsx ou .xls) ou imagem PNG/JPEG/WebP/TIFF.")
    if not data or len(data) > LIMIT:
        raise ValueError("Selecione um arquivo de até 25 MB.")
    locations = []
    notices = []
    if ext == ".docx":
        notices.append("São lidos parágrafos e tabelas do corpo do Word. Imagens, caixas de texto e cabeçalhos de página ficam de fora.")
    try:
        if ext in (".docx", ".xlsx"):
            with ZipFile(BytesIO(data)) as archive:
                if sum(item.file_size for item in archive.infolist()) > 120 * 1024 * 1024:
                    raise ValueError("O conteúdo descompactado excede o limite de leitura.")
        if ext == ".pdf":
            source = pdf_locations(data, notices)
        elif ext == ".docx":
            source = word_locations(data)
        elif ext in (".xlsx", ".xls"):
            source = excel_locations(data, ext, notices)
        else:
            command, installed = ocr.configuration()
            text = ocr.image_text(data, command)
            notices.append("Texto transcrito por OCR local. Confira a transcrição na imagem." if installed else
                           "O servidor está sem os pacotes de OCR. A imagem foi preservada.")
            if text:
                locations.append(Location("Imagem · OCR", text))
            return Extraction(MIME[ext], tuple(locations), " ".join(notices))

        size = 0
        with closing(source) as stream:
            for location in stream:
                remaining = TEXT_LIMIT - size
                if len(locations) == LOCATIONS_LIMIT or len(location.text) > remaining:
                    notices.append("A leitura atingiu o limite de extensão. Divida o documento para comparar o restante.")
                    break
                locations.append(location)
                size += len(location.text)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Não foi possível ler este arquivo. Verifique o formato e tente salvar uma nova cópia.") from exc
    if not locations:
        notices.append("Nenhum texto foi extraído. O arquivo pode ser guardado, mas não gera evidências automáticas.")
    return Extraction(MIME[ext], tuple(locations), " ".join(notices))
