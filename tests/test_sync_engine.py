"""Pruebas de persistencia sin Google Cloud ni llamadas a servicios externos."""
from __future__ import annotations

import unittest

from services.drive_service import DocumentRecord, DriveInventory, WorkRecord, XLSX_MIME
from services.sheets_service import storage_configured, sync_to_sheets
from services.sync_engine import HEADERS, MODIFIED, SchemaMismatch, build_plan

WORK_ID = "workFolderTest100"
DOC_ID = "docDriveTest100"


def snapshot():
    return {name: [list(columns)] for name, columns in HEADERS.items()}


def inventory(*, name="Contrato.pdf", checksum="aaa", works=True, pdf=True):
    return DriveInventory(
        root_id="rootDriveTest100",
        root_name="AUDITORIA_AD_PILOTO",
        works=(WorkRecord(
            id=WORK_ID,
            name="Obra 001",
            pdfs=(DocumentRecord(
                id=DOC_ID, name=name, md5_checksum=checksum,
                modified_time="2026-11-07T12:00:00Z", size_bytes=100,
            ),) if pdf else (),
        ),) if works else (),
        synced_at="2026-11-08T01:00:00Z",
    )


def apply_plan(current, plan):
    """Aplica un batch simulado en memoria respetando número de fila."""
    target = {tab: [list(row) for row in rows] for tab, rows in current.items()}
    for write in plan.updates:
        rows = target[write.sheet]
        while len(rows) < write.row_number:
            rows.append([])
        rows[write.row_number - 1] = list(write.values)
    return target


def record(table, tab, ident):
    index = HEADERS[tab].index(HEADERS[tab][0])
    for row in table[tab][1:]:
        if row and row[index] == ident:
            return dict(zip(HEADERS[tab], row))
    raise LookupError(ident)


class SyncEngineTests(unittest.TestCase):
    def test_first_scan_adds_one_work_one_pdf_and_history(self):
        plan = build_plan(inventory(), snapshot(), now="2026-11-08T01:00:00Z", sync_id="first")
        self.assertEqual((plan.new_works, plan.new_pdfs, plan.modified_pdfs), (1, 1, 0))
        self.assertEqual(plan.events, 2)
        tables = apply_plan(snapshot(), plan)
        self.assertEqual(record(tables, "Documentos", DOC_ID)["md5_checksum"], "aaa")
        self.assertEqual(record(tables, "Documentos", DOC_ID)["tipo_documental"], "CONTRATO")
        self.assertEqual(record(tables, "Obras", WORK_ID)["total_pdf"], "1")
        self.assertEqual(len(tables["Sincronizaciones"]), 2)

    def test_second_scan_does_not_duplicate_entities_or_events(self):
        tables = apply_plan(snapshot(), build_plan(inventory(), snapshot(), now="one"))
        plan = build_plan(inventory(), tables, now="two")
        self.assertEqual((plan.new_works, plan.new_pdfs, plan.events), (0, 0, 0))
        next_tables = apply_plan(tables, plan)
        self.assertEqual(len(next_tables["Obras"]), 2)
        self.assertEqual(len(next_tables["Documentos"]), 2)
        self.assertEqual(len(next_tables["Historial"]), len(tables["Historial"]))
        self.assertEqual(len(next_tables["Sincronizaciones"]), 3)
        self.assertEqual(record(next_tables, "Documentos", DOC_ID)["revision"], "1")

    def test_renaming_pdf_keeps_checksum_and_status(self):
        first = apply_plan(snapshot(), build_plan(inventory(), snapshot(), now="one"))
        plan = build_plan(inventory(name="Cambio_de_nombre.pdf"), first, now="two")
        self.assertEqual(plan.modified_pdfs, 0)
        second = apply_plan(first, plan)
        row = record(second, "Documentos", DOC_ID)
        self.assertEqual(row["estado_procesamiento"], "Pendiente")
        self.assertEqual(row["nombre_archivo"], "Cambio_de_nombre.pdf")
        self.assertEqual(row["tipo_documental"], "")
        self.assertEqual(row["md5_checksum"], "aaa")

    def test_changed_pdf_sets_flag_without_deleting_extraction(self):
        first = apply_plan(snapshot(), build_plan(inventory(), snapshot(), now="one"))
        row = first["Documentos"][1]
        row[HEADERS["Documentos"].index("estado_procesamiento")] = "Analizado"
        row[HEADERS["Documentos"].index("resultado_id")] = "extraction-123"
        plan = build_plan(inventory(checksum="bbb"), first, now="two")
        self.assertEqual(plan.modified_pdfs, 1)
        second = apply_plan(first, plan)
        result = record(second, "Documentos", DOC_ID)
        self.assertEqual(result["estado_procesamiento"], MODIFIED)
        self.assertEqual(result["tipo_documental"], "CONTRATO")
        self.assertEqual(result["resultado_id"], "extraction-123")

    def test_renaming_contract_to_alias_preserves_saved_analysis(self):
        for alias in ("CNT_DIR_CNT.pdf", "CNT_LSI_CNT.pdf", "CNT_LPU_CNT.pdf"):
            with self.subTest(alias=alias):
                first = apply_plan(
                    snapshot(), build_plan(inventory(), snapshot(), now="one")
                )
                previous = first["Documentos"][1]
                previous[HEADERS["Documentos"].index("estado_procesamiento")] = "Analizado"
                previous[HEADERS["Documentos"].index("resultado_id")] = "cache-contract-v2"
                plan = build_plan(inventory(name=alias), first, now="two")
                self.assertEqual(plan.new_pdfs, 0)
                self.assertEqual(plan.modified_pdfs, 0)
                after = apply_plan(first, plan)
                saved = record(after, "Documentos", DOC_ID)
                self.assertEqual(saved["tipo_documental"], "CONTRATO")
                self.assertEqual(saved["estado_procesamiento"], "Analizado")
                self.assertEqual(saved["resultado_id"], "cache-contract-v2")
                self.assertEqual(saved["activo"], "SI")

    def test_removed_file_remains_in_history_but_inactive(self):
        first = apply_plan(snapshot(), build_plan(inventory(), snapshot(), now="one"))
        plan = build_plan(inventory(pdf=False), first, now="two")
        self.assertEqual(plan.removed_pdfs, 1)
        second = apply_plan(first, plan)
        self.assertEqual(record(second, "Documentos", DOC_ID)["activo"], "NO")
        self.assertEqual(record(second, "Obras", WORK_ID)["total_pdf"], "0")

    def test_removed_folder_is_inactive(self):
        first = apply_plan(snapshot(), build_plan(inventory(), snapshot(), now="one"))
        second = apply_plan(first, build_plan(inventory(works=False), first, now="two"))
        self.assertEqual(record(second, "Obras", WORK_ID)["activo"], "NO")

    def test_reappearing_file_preserves_id_and_first_seen(self):
        first = apply_plan(snapshot(), build_plan(inventory(), snapshot(), now="one"))
        second = apply_plan(first, build_plan(inventory(pdf=False), first, now="two"))
        plan = build_plan(inventory(), second, now="three")
        third = apply_plan(second, plan)
        self.assertEqual(plan.new_pdfs, 0)
        self.assertEqual(record(third, "Documentos", DOC_ID)["activo"], "SI")
        self.assertEqual(record(third, "Documentos", DOC_ID)["primera_deteccion_utc"], "one")

    def test_new_document_does_not_modify_prior_record(self):
        first = apply_plan(snapshot(), build_plan(inventory(), snapshot(), now="one"))
        more = DriveInventory(
            root_id="rootDriveTest100", root_name="Test",
            works=(WorkRecord(id=WORK_ID, name="Obra 001", pdfs=(
                DocumentRecord(id=DOC_ID, name="Contrato.pdf", md5_checksum="aaa",
                               modified_time="2026-11-07T12:00:00Z", size_bytes=100),
                DocumentRecord(id="secondDocument100", name="PUC.pdf", md5_checksum="ccc"),
            )),),
            synced_at="two",
        )
        plan = build_plan(more, first, now="two")
        second = apply_plan(first, plan)
        self.assertEqual(plan.new_pdfs, 1)
        self.assertEqual(record(second, "Documentos", DOC_ID)["revision"], "1")
        self.assertEqual(record(second, "Documentos", "secondDocument100")["nombre_archivo"], "PUC.pdf")
        self.assertEqual(record(second, "Documentos", "secondDocument100")["tipo_documental"], "PUC")

    def test_catalog_excel_is_registered_without_counting_as_pdf(self):
        catalog_id = "excelCatalog123"
        source = inventory()
        work = source.works[0]
        catalog = DocumentRecord(
            id=catalog_id, name="CATALOGO.xlsx", mime_type=XLSX_MIME,
            md5_checksum="excelabc", size_bytes=58232,
            modified_time="2026-11-08T01:00:00Z",
        )
        with_excel = DriveInventory(
            source.root_id, source.root_name,
            (WorkRecord(work.id, work.name, work.pdfs,
                        other_files=(catalog,)),),
            source.synced_at,
        )
        current = snapshot()
        first = build_plan(with_excel, current, now="one")
        self.assertEqual(first.new_pdfs, 1)
        after = apply_plan(current, first)
        excel = record(after, "Documentos", catalog_id)
        self.assertEqual(excel["mime_type"], XLSX_MIME)
        self.assertEqual(excel["nombre_archivo"], "CATALOGO.xlsx")
        self.assertEqual(excel["tipo_documental"], "CATALOGO")
        self.assertEqual(record(after, "Obras", WORK_ID)["total_pdf"], "1")
        # El código surge del nombre, incluso si cambia el contenido.
        excel_row = next(r for r in after["Documentos"][1:] if r[0] == catalog_id)
        again = apply_plan(after, build_plan(with_excel, after, now="two"))
        self.assertEqual(record(again, "Documentos", catalog_id)["tipo_documental"], "CATALOGO")
        modified_doc = DocumentRecord(
            id=catalog_id, name="CATALOGO.xlsx", mime_type=XLSX_MIME,
            md5_checksum="changed", size_bytes=58233,
            modified_time="2026-11-08T02:00:00Z",
        )
        changed = DriveInventory(
            source.root_id, source.root_name,
            (WorkRecord(work.id, work.name, work.pdfs,
                        other_files=(modified_doc,)),),
            source.synced_at,
        )
        after_change = apply_plan(again, build_plan(changed, again, now="three"))
        self.assertEqual(record(after_change, "Documentos", catalog_id)["tipo_documental"], "CATALOGO")
        self.assertEqual(record(after_change, "Documentos", catalog_id)["estado_procesamiento"], "Pendiente")

    def test_renaming_to_canonical_code_sets_type_without_reanalysis(self):
        first = apply_plan(snapshot(), build_plan(inventory(name="PADRON.pdf"), snapshot(), now="one"))
        self.assertEqual(record(first, "Documentos", DOC_ID)["tipo_documental"], "")
        renamed = apply_plan(first, build_plan(inventory(name="PUC.pdf"), first, now="two"))
        row = record(renamed, "Documentos", DOC_ID)
        self.assertEqual(row["tipo_documental"], "PUC")
        self.assertEqual(row["md5_checksum"], "aaa")
        self.assertEqual(row["estado_procesamiento"], "Pendiente")

    def test_current_code_is_recomputed_even_if_old_code_was_wrong(self):
        first = apply_plan(snapshot(), build_plan(inventory(name="PUC.pdf"), snapshot(), now="one"))
        first["Documentos"][1][3] = "CONTRATO"
        corrected = apply_plan(first, build_plan(inventory(name="PUC.pdf"), first, now="two"))
        self.assertEqual(record(corrected, "Documentos", DOC_ID)["tipo_documental"], "PUC")

    def test_schema_mismatch_stops_writes(self):
        bad = snapshot()
        bad["Documentos"][0][0] = "bad_header"
        with self.assertRaises(SchemaMismatch):
            build_plan(inventory(), bad)

    def test_duplicate_id_in_existing_sheet_stops(self):
        first = apply_plan(snapshot(), build_plan(inventory(), snapshot(), now="one"))
        first["Documentos"].append(list(first["Documentos"][1]))
        with self.assertRaises(SchemaMismatch):
            build_plan(inventory(), first)


class _Request:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class _Values:
    def __init__(self, tabs):
        self.tabs = tabs
        self.last_write = None

    def batchGet(self, **kwargs):
        return _Request({"valueRanges": [{"values": self.tabs[tab]} for tab in HEADERS]})

    def batchUpdate(self, **kwargs):
        self.last_write = kwargs["body"]["data"]
        return _Request({"totalUpdatedRows": len(self.last_write)})


class _Spreadsheets:
    def __init__(self, tabs, *, row_counts=None):
        self.v = _Values(tabs)
        self.row_counts = {
            tab: (row_counts or {}).get(tab, 1000)
            for tab in HEADERS
        }
        self.resize_calls = []
        self.fail_resize = False

    def values(self):
        return self.v

    def get(self, **kwargs):
        return _Request({
            "sheets": [
                {"properties": {
                    "title": tab, "sheetId": index + 101,
                    "gridProperties": {"rowCount": count},
                }}
                for index, (tab, count) in enumerate(self.row_counts.items())
            ],
        })

    def batchUpdate(self, **kwargs):
        if self.fail_resize:
            raise RuntimeError("No se pudo ampliar la cuadrícula")
        requests = kwargs["body"]["requests"]
        self.resize_calls.append(requests)
        for request in requests:
            update = request["updateSheetProperties"]
            sheet_id = update["properties"]["sheetId"]
            new_rows = update["properties"]["gridProperties"]["rowCount"]
            tab = list(self.row_counts)[sheet_id - 101]
            self.row_counts[tab] = new_rows
        return _Request({"replies": [{} for _ in requests]})


class _Client:
    def __init__(self, tabs, *, row_counts=None):
        self.sheet = _Spreadsheets(tabs, row_counts=row_counts)

    def spreadsheets(self):
        return self.sheet


class SheetsServiceTests(unittest.TestCase):
    def test_saves_sync_in_single_batch(self):
        client = _Client(snapshot())
        plan = sync_to_sheets(client, "spreadsheetTest100", inventory())
        self.assertEqual(plan.new_pdfs, 1)
        ranges = [write["range"] for write in client.sheet.v.last_write]
        self.assertTrue(any(r.startswith("'Obras'!A2:") for r in ranges))
        self.assertTrue(any(r.startswith("'Documentos'!A2:") for r in ranges))
        self.assertTrue(any(r.startswith("'Sincronizaciones'!A2:") for r in ranges))

    def test_regular_sync_does_not_resize_when_rows_fit(self):
        client = _Client(snapshot())
        sync_to_sheets(client, "spreadsheetTest100", inventory())
        self.assertEqual(client.sheet.resize_calls, [])
        self.assertEqual(client.sheet.row_counts["Historial"], 1000)

    def test_overflow_of_historical_events_expands_historial_only(self):
        old = snapshot()
        # Reproducir el escenario real: 863 eventos ya escritos en
        # Historial y nuevas obras que superan la fila física 1,000.
        for i in range(863):
            old["Historial"].append([
                f"event_{i}", f"sync_{i}", "2026-12-01", "Documento",
                f"doc_{i}", f"work_{i}", "Nuevo", "", "", "histórico",
            ])
        items = tuple(
            WorkRecord(
                id=f"new_work_{i}", name=f"Obra {i}",
                pdfs=(DocumentRecord(
                    id=f"new_pdf_{i}", name="CNT_DIR_CNT.pdf",
                    md5_checksum=f"md5_{i}", modified_time="2026-12-07",
                    size_bytes=1234,
                ),),
            )
            for i in range(80)
        )
        inv = DriveInventory(
            root_id="rootDriveTest100", root_name="AUDITORIA_AD_PILOTO",
            works=items, synced_at="2026-12-07",
        )
        client = _Client(old)
        plan = sync_to_sheets(client, "spreadsheetTest100", inv)
        self.assertEqual(plan.events, 160)
        self.assertTrue(client.sheet.resize_calls)
        self.assertGreaterEqual(client.sheet.row_counts["Historial"], 1024)
        self.assertEqual(client.sheet.row_counts["Documentos"], 1000)
        self.assertEqual(client.sheet.row_counts["Obras"], 1000)
        written = client.sheet.v.last_write
        self.assertTrue(any(
            entry["range"].startswith("'Historial'!A1024:")
            for entry in written
        ))

    def test_multiple_sheets_resize_together_without_losing_existing_data(self):
        base = snapshot()
        works = tuple(
            WorkRecord(
                id=f"w_{i}", name=f"Obra {i}",
                pdfs=(DocumentRecord(id=f"d_{i}", name="CONTRATO.pdf"),),
            )
            for i in range(1050)
        )
        inv = DriveInventory(
            root_id="root", root_name="AUDITORIA_AD_PILOTO",
            works=works, synced_at="2026-12-07",
        )
        client = _Client(base)
        plan = sync_to_sheets(client, "spreadsheetTest100", inv)
        self.assertEqual(plan.new_works, 1050)
        self.assertEqual(plan.new_pdfs, 1050)
        self.assertGreater(client.sheet.row_counts["Historial"], 2100)
        self.assertGreater(client.sheet.row_counts["Obras"], 1050)
        self.assertGreater(client.sheet.row_counts["Documentos"], 1050)
        self.assertEqual(client.sheet.row_counts["Sincronizaciones"], 1000)
        self.assertEqual(len(client.sheet.resize_calls), 1)
        # Filas existentes siguen disponibles; sólo se agregan filas vacías.
        self.assertEqual(base["Obras"], snapshot()["Obras"])

    def test_failed_resize_prevents_document_and_history_writes(self):
        client = _Client(snapshot(), row_counts={
            "Obras": 1, "Documentos": 1,
            "Sincronizaciones": 1, "Historial": 1,
        })
        client.sheet.fail_resize = True
        with self.assertRaisesRegex(RuntimeError, "ampliar"):
            sync_to_sheets(client, "spreadsheetTest100", inventory())
        self.assertIsNone(client.sheet.v.last_write)

    def test_storage_requires_both_secret_sections(self):
        self.assertFalse(storage_configured({}))
        self.assertFalse(storage_configured({"storage": {"spreadsheet_id": "a" * 30}}))
        self.assertTrue(storage_configured({
            "storage": {"spreadsheet_id": "a" * 30},
            "gcp_service_account": {"client_email": "test", "private_key": "test"},
        }))


if __name__ == "__main__":
    unittest.main()
