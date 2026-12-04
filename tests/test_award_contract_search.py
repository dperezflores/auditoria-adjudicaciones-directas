"""Filtro de búsqueda AD-06: solo afecta la vista, no Google Sheets ni Gemini."""
from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path
import unittest

from services.award_contract_search import search_award_contracts
from tests.test_award_limits import contract


ROOT = Path(__file__).resolve().parents[1]


def _records():
    base = contract()
    first = replace(
        base,
        obra_id="obra-143",
        documento_id="pdf-143",
        cache_key="cache-143",
        nombre_carpeta="00_143_25_Banquetas_Manzanares",
        signature_year="2025",
        full_values={
            **base.full_values,
            "numero_contrato": "A-2510/0143/2025",
            "contratista": "CONSTRUCCIONES SOLÁN, S.A. DE C.V.",
            "rfc": "CSO010101AA1",
            "obra_servicio": "Construcción de banquetas en Manzanares",
        },
    )
    second = replace(
        base,
        obra_id="obra-535",
        documento_id="pdf-535",
        cache_key="cache-535",
        nombre_carpeta="00_535_23_Estación_Transferencia_Gaona",
        signature_year="2023",
        full_values={
            **base.full_values,
            "numero_contrato": "I-2510/0535/2023",
            "contratista": "AGREGADOS LA ROCA SA DE CV",
            "rfc": "ALR010101AA1",
            "obra_servicio": "Estación de transferencia metropolitana Gaona",
        },
    )
    return first, second


class AwardContractSearchTests(unittest.TestCase):
    def test_empty_query_returns_all_existing_records_without_changes(self):
        records = _records()
        self.assertEqual(search_award_contracts(records, ""), records)
        self.assertEqual(search_award_contracts(records, "   "), records)

    def test_search_by_folder_number_company_and_rfc(self):
        records = _records()
        for query in (
            "Manzanares", "banquetas", "A-2510/0143/2025",
            "construcciones solan", "CSO010101AA1",
            "00_143_25", "2025",
        ):
            with self.subTest(query=query):
                self.assertEqual(
                    search_award_contracts(records, query), (records[0],),
                )
        for query in (
            "Estacion", "Gaona", "I-2510/0535/2023",
            "AGREGADOS LA ROCA", "ALR010101AA1", "2023",
        ):
            with self.subTest(query=query):
                self.assertEqual(
                    search_award_contracts(records, query), (records[1],),
                )

    def test_multiple_words_and_unknown_query(self):
        records = _records()
        self.assertEqual(
            search_award_contracts(records, "Gaona AGREGADOS"),
            (records[1],),
        )
        self.assertEqual(search_award_contracts(records, "contrato-inexistente"), ())
        self.assertEqual(search_award_contracts((), "Gaona"), ())

    def test_auditor_corrected_contractor_is_searchable(self):
        records = _records()
        edited = replace(
            records[0],
            verification={"campos": {"contratista": "SOLUCIONES PARA AUDITORÍA"}},
        )
        self.assertEqual(
            search_award_contracts((edited, records[1]), "soluciones auditoria"),
            (edited,),
        )

    def test_ui_search_between_title_and_metrics_and_scopes_all_outputs(self):
        src = (ROOT / "ui" / "pruebas_adjudicacion.py").read_text("utf-8")
        ast.parse(src)
        self.assertIn('key="award_limits_contract_search"', src)
        self.assertIn('"Buscar contrato u obra"', src)
        self.assertIn("searched = search_award_contracts(scoped, search)", src)
        self.assertIn("for record in searched", src)
        self.assertIn('if not searched:', src)
        self.assertIn('"No se encontraron contratos que coincidan con la búsqueda."', src)
        self.assertLess(
            src.index('st.markdown("### Evaluación automática de los contratos")'),
            src.index('"Buscar contrato u obra"'),
        )
        self.assertLess(
            src.index('"Buscar contrato u obra"'),
            src.index('a.metric("Contratos",len(df))'),
        )
        self.assertIn('data=df.to_csv(index=False).encode("utf-8-sig")', src)
        self.assertIn('record, automatic=evaluations[chosen]', src)
        self.assertIn('key=f"award_limits_selectable_work_table_{selection_signature}"', src)
        self.assertIn('for record in searched\n', src)
        self.assertIn('record.documento_id', src)


if __name__ == "__main__":
    unittest.main()
