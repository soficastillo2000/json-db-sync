"""Tests del pipeline: carga/validación de JSON y motor de upsert."""

import json
import sqlite3

import pytest

from jsondbsync.engine import UpsertEngine
from jsondbsync.loader import load_export


@pytest.fixture
def export_file(tmp_path):
    def _write(data):
        p = tmp_path / "export.json"
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return p
    return _write


class TestLoader:
    def test_normaliza_claves_inconsistentes(self, export_file):
        p = export_file([{"id ": "1", "Estado": "OK"}])
        r = load_export(p, key_fields=["ID"])
        assert r.records == [{"ID": "1", "ESTADO": "OK"}]

    def test_soporta_envoltorio_value(self, export_file):
        p = export_file({"value": [{"id": "1"}]})
        r = load_export(p, key_fields=["id"])
        assert len(r.records) == 1

    def test_rechaza_llave_vacia_sin_botar_corrida(self, export_file):
        p = export_file([{"id": ""}, {"id": "2"}])
        r = load_export(p, key_fields=["id"])
        assert len(r.records) == 1
        assert len(r.rejected) == 1
        assert "obligatorios" in r.rejected[0][1]

    def test_json_truncado_da_error_claro(self, tmp_path):
        p = tmp_path / "roto.json"
        p.write_text('[{"id": "1"}, {"id"', encoding="utf-8")
        with pytest.raises(ValueError, match="truncado"):
            load_export(p, key_fields=["id"])

    def test_archivo_inexistente(self):
        with pytest.raises(FileNotFoundError):
            load_export("no_existe.json", key_fields=["id"])

    def test_bom_de_windows(self, tmp_path):
        p = tmp_path / "bom.json"
        p.write_bytes(b'\xef\xbb\xbf[{"id": "1"}]')
        r = load_export(p, key_fields=["id"])
        assert len(r.records) == 1


class TestUpsertEngine:
    def _engine(self, tmp_path, **kw):
        return UpsertEngine(tmp_path / "t.db", "DESTINO", key_fields=["ID"], **kw)

    def test_inserta_y_es_idempotente(self, tmp_path):
        e = self._engine(tmp_path)
        registros = [{"ID": "1", "V": "a"}, {"ID": "2", "V": "b"}]
        s1 = e.sync(registros)
        assert (s1.inserted, s1.updated, s1.unchanged) == (2, 0, 0)
        s2 = e.sync(registros)
        assert (s2.inserted, s2.updated, s2.unchanged) == (0, 0, 2)

    def test_actualiza_cuando_cambia_el_valor(self, tmp_path):
        e = self._engine(tmp_path)
        e.sync([{"ID": "1", "V": "a"}])
        s = e.sync([{"ID": "1", "V": "MODIFICADO"}])
        assert (s.inserted, s.updated, s.unchanged) == (0, 1, 0)
        con = sqlite3.connect(e.db_path)
        assert con.execute('SELECT "V" FROM "DESTINO"').fetchone()[0] == "MODIFICADO"

    def test_procesa_en_lotes(self, tmp_path):
        e = self._engine(tmp_path, batch_size=10)
        registros = [{"ID": str(i), "V": str(i)} for i in range(35)]
        s = e.sync(registros)
        assert s.inserted == 35

    def test_llave_ausente_en_columnas_lanza_error(self, tmp_path):
        e = self._engine(tmp_path)
        with pytest.raises(ValueError, match="llave"):
            e.ensure_table(["OTRA_COLUMNA"])

    def test_valores_anidados_se_serializan(self, tmp_path):
        e = self._engine(tmp_path)
        s = e.sync([{"ID": "1", "META": {"origen": "formulario"}}])
        assert s.inserted == 1
        con = sqlite3.connect(e.db_path)
        valor = con.execute('SELECT "META" FROM "DESTINO"').fetchone()[0]
        assert json.loads(valor) == {"origen": "formulario"}

    def test_sync_vacio_no_falla(self, tmp_path):
        assert self._engine(tmp_path).sync([]).total == 0


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
