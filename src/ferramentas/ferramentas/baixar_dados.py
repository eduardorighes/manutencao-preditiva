"""uv run baixar-dados — baixa o C-MAPSS da fonte oficial da NASA e extrai em src/dados/.

Fonte: NASA Prognostics Center of Excellence (PCoE) Data Set Repository,
https://www.nasa.gov/intelligent-systems-division/discovery-and-systems-health/pcoe/pcoe-data-set-repository/
item "6. Turbofan Engine Degradation Simulation", que aponta para o arquivo abaixo.
"""

from __future__ import annotations

import io
import sys
import urllib.request
import zipfile
from pathlib import Path

from ferramentas.caminhos import ARQUIVOS_FD001, DADOS, dados_presentes

URL = "https://phm-datasets.s3.amazonaws.com/NASA/6.+Turbofan+Engine+Degradation+Simulation+Data+Set.zip"
PAGINA = "https://www.nasa.gov/intelligent-systems-division/discovery-and-systems-health/pcoe/pcoe-data-set-repository/"

INSTRUCOES_MANUAIS = f"""
Não foi possível baixar o dataset automaticamente.

Faça o download manual:
  1. Abra {PAGINA}
  2. Procure "6. Turbofan Engine Degradation Simulation" e baixe o .zip
     (link direto: {URL}).
  3. O .zip contém outro .zip, "CMAPSSData.zip". Extraia-o.
  4. Copie para {DADOS} pelo menos estes arquivos:
       {", ".join(ARQUIVOS_FD001)} e readme.txt
     Alternativa: coloque o .zip baixado (qualquer um dos dois) em {DADOS}
     e rode de novo `uv run baixar-dados`, que ele será extraído.
"""


def _extrair(conteudo: bytes) -> list[str]:
    """Extrai os .txt do C-MAPSS, abrindo zips aninhados se preciso."""
    extraidos: list[str] = []
    with zipfile.ZipFile(io.BytesIO(conteudo)) as zf:
        for info in zf.infolist():
            nome = Path(info.filename).name
            if nome.lower().endswith(".zip"):
                extraidos += _extrair(zf.read(info))
            elif nome.lower().endswith(".txt") and (nome.startswith(("train_", "test_", "RUL_")) or nome == "readme.txt"):
                # grava só pelo nome do arquivo (evita caminhos fora de src/dados)
                (DADOS / nome).write_bytes(zf.read(info))
                extraidos.append(nome)
            elif nome.lower().endswith(".pdf"):
                (DADOS / nome).write_bytes(zf.read(info))
    return extraidos


def main() -> None:
    DADOS.mkdir(parents=True, exist_ok=True)
    if dados_presentes():
        print(f"Dados já presentes em {DADOS}. Nada a fazer.")
        return

    locais = sorted(DADOS.glob("*.zip"))
    try:
        if locais:
            print(f"Extraindo {locais[0].name} encontrado em {DADOS} ...")
            conteudo = locais[0].read_bytes()
        else:
            print(f"Baixando o C-MAPSS de {URL} (~12 MB) ...")
            req = urllib.request.Request(URL, headers={"User-Agent": "manutencao-preditiva/1.0"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                conteudo = resp.read()
        extraidos = _extrair(conteudo)
    except Exception as erro:  # rede, link mudou, zip corrompido...
        print(f"Erro: {erro}", file=sys.stderr)
        print(INSTRUCOES_MANUAIS, file=sys.stderr)
        sys.exit(1)

    if not dados_presentes():
        print(f"O arquivo não continha {ARQUIVOS_FD001}.", file=sys.stderr)
        print(INSTRUCOES_MANUAIS, file=sys.stderr)
        sys.exit(1)
    print(f"Pronto: {len(extraidos)} arquivos extraídos em {DADOS}.")


if __name__ == "__main__":
    main()
