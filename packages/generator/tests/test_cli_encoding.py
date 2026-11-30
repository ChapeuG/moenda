"""O CLI não pode quebrar quando a saída vai para pipe ou arquivo numa página de código sem emojis (cp1252)."""

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
CONTRATOS = REPO / "examples" / "loja" / "contracts" / "loja"


def test_generate_com_saida_redirecionada_em_cp1252(tmp_path):
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    saida = tmp_path / "saida"
    proc = subprocess.run(
        [sys.executable, "-c", "from moenda.cli import main; main()", "generate",
         "--contract", str(CONTRATOS), "--output-dir", str(saida), "--naming-dir", str(saida / "naming")],
        capture_output=True, env=env, cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert b"UnicodeEncodeError" not in proc.stderr
    assert (saida / "ingestion-config" / "loja" / "cliente.ingestion.yml").exists()
