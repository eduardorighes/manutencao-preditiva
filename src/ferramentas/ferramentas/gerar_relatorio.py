"""uv run gerar-relatorio — compila relatorio/relatorio.typ em relatorio/relatorio.pdf.

Usa o pacote Python `typst` (o compilador Typst embutido numa wheel): não precisa de LaTeX
nem de instalar o Typst. Os números do texto são lidos pelo próprio Typst dos arquivos em
relatorio/resultados/, gerados pelas ferramentas `treinar-offline`, `coletar-resultados`,
`simular-queda` e `testar-seguranca`. No fim, confere se o PDF tem no máximo 10 páginas.
"""

from __future__ import annotations

import sys

import typst
from pypdf import PdfReader

from ferramentas.caminhos import RELATORIO, RESULTADOS

LIMITE_PAGINAS = 10
NECESSARIOS = ("treino_offline.json", "eda_resumo.json", "simulacao.json", "seguranca.json",
               "resiliencia_f2.json", "resiliencia_f3.json")


def main() -> None:
    faltando = [n for n in NECESSARIOS if not (RESULTADOS / n).exists()]
    if faltando:
        sys.exit(f"Faltam arquivos de resultado em {RESULTADOS}: {faltando}. "
                 "Rode a simulação e as ferramentas de coleta antes (veja relatorio/README.md).")
    fonte = RELATORIO / "relatorio.typ"
    pdf = RELATORIO / "relatorio.pdf"
    try:
        typst.compile(str(fonte), output=str(pdf), root=str(RELATORIO))
    except typst.TypstError as erro:
        sys.exit(f"Erro ao compilar o relatório:\n{erro}")
    paginas = len(PdfReader(pdf).pages)
    print(f"PDF gerado: {pdf} ({paginas} páginas)")
    if paginas > LIMITE_PAGINAS:
        sys.exit(f"ATENÇÃO: o relatório tem {paginas} páginas; o limite é {LIMITE_PAGINAS}. Corte texto.")
    print(f"OK: dentro do limite de {LIMITE_PAGINAS} páginas.")


if __name__ == "__main__":
    main()
