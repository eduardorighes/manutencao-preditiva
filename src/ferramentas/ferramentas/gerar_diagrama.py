"""uv run gerar-diagrama — regenera relatorio/figuras/arquitetura.png a partir do .dot (requer Graphviz)."""

from __future__ import annotations

import shutil
import subprocess
import sys

from ferramentas.caminhos import FIGURAS


def main() -> None:
    dot = shutil.which("dot")
    if dot is None:
        sys.exit("Graphviz (comando `dot`) não encontrado. Ele só é necessário para regenerar o diagrama; "
                 "o PNG versionado em relatorio/figuras/ já pode ser usado.")
    fonte = FIGURAS / "arquitetura.dot"
    subprocess.run([dot, "-Tpng", "-Gdpi=220", str(fonte), "-o", str(FIGURAS / "arquitetura.png")], check=True)
    print(f"Diagrama gerado em {FIGURAS / 'arquitetura.png'}")


if __name__ == "__main__":
    main()
