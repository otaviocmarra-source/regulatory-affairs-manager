"""Comparação local por campos explícitos, com citações das versões selecionadas."""

import hashlib
import itertools
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Field:
    name: str
    severity: str
    aliases: tuple[str, ...]
    action: str


FIELDS = (
    Field("Composição", "Alta", ("composição", "composição química", "materiais", "composition", "materials"),
          "Conferir componentes, concentrações e unidade de medida nas versões originais."),
    Field("Indicação", "Alta", ("indicação", "indicações", "indicação de uso", "finalidade pretendida", "uso pretendido",
                                "intended use", "intended purpose", "indications", "indications for use"),
          "Conferir a indicação pretendida com a documentação clínica e a instrução de uso."),
    Field("População-alvo", "Alta", ("população-alvo", "população alvo", "população de pacientes", "target population",
                                      "target patient population", "patient population"),
          "Conferir população elegível e eventuais restrições nos documentos originais."),
    Field("Contraindicações", "Alta", ("contraindicação", "contraindicações", "contra-indicações", "contraindications"),
          "Conferir as contraindicações com as informações de risco e de uso."),
    Field("Armazenamento", "Média", ("armazenamento", "condições de armazenamento", "temperatura de armazenamento",
                                     "storage", "storage conditions", "storage temperature"),
          "Conferir condições, faixas e unidades face aos dados de estabilidade."),
    Field("Esterilização", "Alta", ("esterilização", "método de esterilização", "esterilizado por", "sterilization",
                                    "sterilisation", "sterilization method", "sterilised by", "sterilized by"),
          "Conferir o método declarado e a documentação de validação aplicável."),
    Field("Validade", "Alta", ("validade", "prazo de validade", "vida de prateleira", "shelf life", "shelf-life"),
          "Conferir prazo, unidade e condições de validade com a documentação de estabilidade."),
    Field("Apresentação comercial", "Média", ("apresentação", "apresentação comercial", "apresentações comerciais",
                                               "commercial presentation", "pack size", "packaging configuration"),
          "Conferir quantidade por embalagem e variante comercial para o mesmo modelo."),
    Field("Parâmetros reológicos", "Alta", ("parâmetros reológicos", "rheological parameters", "viscosidade",
                                            "viscosity", "módulo elástico", "storage modulus",
                                            "módulo viscoso", "loss modulus"),
          "Conferir parâmetro, unidade, método, condições de ensaio e especificação da variante."),
)


def normalized_label(value):
    ascii_text = "".join(c for c in unicodedata.normalize("NFD", value) if not unicodedata.combining(c))
    return re.sub(r"[-\s]+", " ", ascii_text.lower().strip())


def normalized_value(value):
    # Keep punctuation, signs, numbers and unit case significant.
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", value)).strip()


ALIASES = {normalized_label(alias): field for field in FIELDS for alias in field.aliases}
PARAMETERS = {
    "viscosity": "viscosidade",
    "viscosidade": "viscosidade",
    "storage modulus": "módulo elástico",
    "modulo elastico": "módulo elástico",
    "loss modulus": "módulo viscoso",
    "modulo viscoso": "módulo viscoso",
}
LABELED = re.compile(r"^\s*(?:[\d.]+[.)]?\s+|[•*\-]\s+)?(?P<label>[^:\t]{1,100})\s*[:\t]\s*(?P<value>.*)$")
PLACEHOLDERS = {"-", "—", "–", "n/a", "na", "não se aplica", "a definir", "tbd"}


@dataclass(frozen=True)
class Source:
    version_id: int
    locations: tuple[dict[str, str], ...]


@dataclass(frozen=True)
class Evidence:
    version_id: int
    location: str
    excerpt: str
    value: str


@dataclass(frozen=True)
class Finding:
    field: str
    severity: str
    suggestion: str
    left: Evidence
    right: Evidence
    fingerprint: str


@dataclass(frozen=True)
class Comparison:
    findings: tuple[Finding, ...]
    covered: tuple[tuple[str, int], ...]
    ambiguous: tuple[str, ...]


class ComparisonEngine(Protocol):
    """An explicitly approved future engine can implement this contract."""

    def compare(self, sources: list[Source]) -> Comparison:
        ...


def collect(source):
    by_field = defaultdict(dict)
    for location in source.locations:
        for line in location["text"].splitlines():
            match = LABELED.match(line)
            if not match:
                continue
            label = normalized_label(match["label"])
            field = ALIASES.get(label)
            value = normalized_value(match["value"])
            if not field or not value or value.casefold() in PLACEHOLDERS:
                continue
            key = (field.name, PARAMETERS.get(label, ""))
            by_field[key].setdefault(value, Evidence(source.version_id, location["label"], line.strip(), value))
    return by_field


class LocalComparison:
    def compare(self, sources: list[Source]) -> Comparison:
        findings = []
        ambiguous = set()
        occurrences = defaultdict(set)
        data = {source.version_id: collect(source) for source in sources}
        fields = {field.name: field for field in FIELDS}
        for version_id, entries in data.items():
            for field_name, _ in entries:
                occurrences[field_name].add(version_id)
        for version_a, version_b in itertools.combinations(sorted(data), 2):
            left, right = data[version_a], data[version_b]
            for key in sorted(left.keys() | right.keys()):
                field_name, parameter = key
                name = f"{field_name} · {parameter}" if parameter else field_name
                values_a, values_b = left.get(key, {}), right.get(key, {})
                if len(values_a) > 1 or len(values_b) > 1:
                    ambiguous.add(name)
                    continue
                if not values_a or not values_b or values_a.keys() == values_b.keys():
                    continue
                a, b = next(iter(values_a.values())), next(iter(values_b.values()))
                field = fields[field_name]
                fingerprint = hashlib.sha256(
                    json.dumps([name, version_a, version_b, a.location, a.excerpt, b.location, b.excerpt],
                               ensure_ascii=False).encode("utf-8")
                ).hexdigest()
                findings.append(Finding(name, field.severity, field.action, a, b, fingerprint))
        covered = tuple((field.name, len(occurrences[field.name])) for field in FIELDS)
        return Comparison(tuple(findings), covered, tuple(sorted(ambiguous)))
