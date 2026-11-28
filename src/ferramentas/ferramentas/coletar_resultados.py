"""uv run coletar-resultados — lê o MongoDB após uma execução completa e gera métricas e gráficos.

Saídas:
  relatorio/resultados/simulacao.json   métricas da simulação (modelos, ações, erro, sistema)
  relatorio/resultados/acoes.csv        uma linha por motor ao vivo (alerta × falha)
  relatorio/resultados/modelos.csv      histórico de versões
  relatorio/figuras/*.png               gráficos usados no relatório
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from comum import config  # noqa: E402
from comum.metricas import A_TEMPO, CEDO_DEMAIS, TARDE, classificar_acao, rmse  # noqa: E402
from ferramentas.caminhos import FIGURAS, RESULTADOS, compose, salvar_json  # noqa: E402

FABRICAS_AO_VIVO = ("f1", "f2", "f3")

# Paleta categórica validada (skill de visualização, modo claro) e cores de status
AZUL, LARANJA, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
BOM, ALERTA, CRITICO = "#0ca30c", "#fab219", "#d03b3b"
TEXTO, TEXTO2, GRADE = "#0b0b0b", "#52514e", "#e4e3df"

plt.rcParams.update({
    "font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9, "axes.edgecolor": TEXTO2,
    "axes.labelcolor": TEXTO, "xtick.color": TEXTO2, "ytick.color": TEXTO2, "axes.grid": True,
    "grid.color": GRADE, "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "figure.dpi": 200, "savefig.bbox": "tight", "lines.linewidth": 2,
})


def exportar() -> dict:
    r = compose("exec", "-T", "dashboard", "python", "-m", "dashboard.exportar", timeout=300)
    return json.loads(r.stdout)


def _dt(serie: pd.Series) -> pd.Series:
    return pd.to_datetime(serie, utc=True, format="ISO8601")


def _pct(valores, p) -> float:
    return float(np.percentile(valores, p)) if len(valores) else float("nan")


def metricas_modelos(modelos: list[dict]) -> list[dict]:
    return [{
        "versao": m["versao"], "motores_no_treino": m["motores_no_treino"], "linhas_treino": m["linhas_treino"],
        "rmse": m["metricas"]["rmse"], "score_nasa": m["metricas"]["score_nasa"],
        "rmse_sem_teto": m["metricas"].get("rmse_sem_teto"),
        "cv_rmse": m["validacao_cruzada"]["rmse_medio"], "status_final": m["status"],
        "promovido": m["status"] in ("producao", "arquivado"), "duracao_s": m["duracao_s"],
        "treinado_em": m["treinado_em"], "sha256": m["sha256"],
    } for m in sorted(modelos, key=lambda m: m["versao"])]


def main() -> None:
    print("Exportando o MongoDB pelo container do dashboard (usuário só de leitura)...")
    d = exportar()
    FIGURAS.mkdir(parents=True, exist_ok=True)
    motores = pd.DataFrame(d["motores"]).rename(columns={"_id": "motor"})
    pred = pd.DataFrame(d["predicoes"])
    leit = pd.DataFrame(d["leituras"])
    alertas = pd.DataFrame(d["alertas"])
    modelos = metricas_modelos(d["modelos"])
    offline_ref = json.loads((RESULTADOS / "treino_offline.json").read_text(encoding="utf-8"))

    ao_vivo = motores[motores["fabrica"].isin(FABRICAS_AO_VIVO)]
    falhos = ao_vivo[ao_vivo["status"] == "falhou"]
    print(f"{len(motores)} motores ({len(ao_vivo)} ao vivo, {len(falhos)} ao vivo já falharam), "
          f"{len(leit)} leituras, {len(pred)} predições, {len(alertas)} alertas, {len(modelos)} modelos")

    # --- ações preventivas -----------------------------------------------
    leit["ts_ingestao"] = _dt(leit["ts_ingestao"])
    leit["ts_gateway"] = _dt(leit["ts_gateway"])
    # horário real da falha na fábrica = horário (no gateway) da última leitura do motor
    falha_real = leit.sort_values("ciclo").groupby("motor")["ts_gateway"].last()
    alerta_por_motor = {a["motor"]: a for a in d["alertas"]}
    acoes = []
    for _, m in falhos.iterrows():
        a = alerta_por_motor.get(m["motor"])
        ciclo_alerta = a["ciclo"] if a else None
        acoes.append({
            "motor": m["motor"], "fabrica": m["fabrica"], "ciclo_falha": int(m["ciclo_falha"]),
            "ciclo_alerta": ciclo_alerta, "antecedencia": (int(m["ciclo_falha"]) - ciclo_alerta) if a else None,
            "rul_previsto_no_alerta": a["rul_previsto"] if a else None,
            "classe": classificar_acao(ciclo_alerta, int(m["ciclo_falha"])),
            "atrasado": bool(a["atrasado"]) if a else None,
            "modelo_versao": a["modelo_versao"] if a else None,
            "manutencao_agendada_no_gateway": m.get("manutencao_agendada_gateway") == True,  # noqa: E712 (pode ser NaN)
            # o comando saiu da nuvem antes de o motor falhar no relógio real da fábrica?
            "alerta_antes_da_falha_real": bool(a and pd.Timestamp(a["ts"]) < falha_real[m["motor"]]),
            "folga_real_s": (falha_real[m["motor"]] - pd.Timestamp(a["ts"])).total_seconds() if a else None,
        })
    acoes_df = pd.DataFrame(acoes).sort_values("motor")
    acoes_df.to_csv(RESULTADOS / "acoes.csv", index=False)
    contagem = Counter(acoes_df["classe"])
    antecedencias = acoes_df["antecedencia"].dropna()

    # --- erro em produção (motores ao vivo que falharam) ------------------
    pred_av = pred.merge(falhos[["motor", "ciclo_falha"]], on="motor")
    pred_av["rul_real"] = pred_av["ciclo_falha"] - pred_av["ciclo"]
    pred_av["rul_real_teto"] = pred_av["rul_real"].clip(upper=config.TETO_RUL)
    pred_av["erro"] = pred_av["rul_previsto"] - pred_av["rul_real_teto"]
    criticos = pred_av[pred_av["rul_real"] <= 50]
    erro_prod = {
        "predicoes": int(len(pred_av)),
        "rmse_todas": rmse(pred_av["rul_real_teto"], pred_av["rul_previsto"]),
        "rmse_rul_real_ate_50": rmse(criticos["rul_real_teto"], criticos["rul_previsto"]),
        "vies_rul_real_ate_50": float(criticos["erro"].mean()),
        "rmse_bruto_todas": rmse(pred_av["rul_real_teto"], pred_av["rul_bruto"].clip(0, config.TETO_RUL)),
        "por_versao": {int(v): {"predicoes": int(len(g)), "rmse": rmse(g["rul_real_teto"], g["rul_previsto"])}
                       for v, g in pred_av.groupby("modelo_versao")},
    }

    # --- sistema ----------------------------------------------------------
    por_seg = leit.set_index("ts_ingestao").resample("1s").size()
    vivo = leit[leit["fabrica"].isin(FABRICAS_AO_VIVO)]
    ini_vivo, fim_vivo = vivo["ts_gateway"].min(), vivo["ts_gateway"].max()
    # latência de ingestão só das fábricas ao vivo e de leituras que não ficaram no buffer
    # (no despejo do histórico as mensagens entram em fila de propósito)
    lat_ingest = ((vivo["ts_ingestao"] - vivo["ts_gateway"]).dt.total_seconds() * 1000)[~vivo["offline"]]
    no_prazo = pred[~pred["atrasado"]]["latencia_ms"]
    atrasadas = pred[pred["atrasado"]]
    ts_falhas = _dt(motores["ts_falha"].dropna())
    inicio_sim = leit["ts_gateway"].min()
    est = (d["estatisticas"] or [{}])[0]
    sistema = {
        "inicio": inicio_sim.isoformat(), "fim_ultima_falha": ts_falhas.max().isoformat(),
        "duracao_min": (ts_falhas.max() - inicio_sim).total_seconds() / 60,
        "duracao_ao_vivo_min": (fim_vivo - ini_vivo).total_seconds() / 60,
        "leituras_total": int(len(leit)), "leituras_ao_vivo": int(len(vivo)),
        "vazao_pico_msgs_s": int(por_seg.max()),
        "vazao_media_ao_vivo_msgs_s": float(len(vivo) / max((fim_vivo - ini_vivo).total_seconds(), 1)),
        "latencia_ingestao_ms": {"media": float(lat_ingest.mean()), "p50": _pct(lat_ingest, 50),
                                 "p95": _pct(lat_ingest, 95), "p99": _pct(lat_ingest, 99)},
        "latencia_predicao_ms": {"n": int(len(no_prazo)), "media": float(no_prazo.mean()), "p50": _pct(no_prazo, 50),
                                 "p95": _pct(no_prazo, 95), "p99": _pct(no_prazo, 99), "max": float(no_prazo.max())},
        "predicoes_atrasadas": int(len(atrasadas)),
        "atraso_max_s": float(atrasadas["latencia_ms"].max() / 1000) if len(atrasadas) else 0.0,
        "alertas_atrasados": int(alertas["atrasado"].sum()) if len(alertas) else 0,
        "ingestao": {k: v for k, v in est.items() if k != "_id"},
        "mensagens_recusadas": len(d["rejeitadas"]),
        "eventos_gateway": Counter(e["status"] for e in d["eventos_gateway"]),
        "eventos_modelo": Counter(e["evento"] for e in d["eventos_modelo"]),
    }

    producao = max((m for m in d["modelos"] if m["status"] == "producao"), key=lambda m: m["versao"])
    resultado = {
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "parametros": {"limite_alerta": config.LIMITE_ALERTA, "ciclos_consecutivos": config.CICLOS_CONSECUTIVOS,
                       "alfa_suavizacao": config.ALFA_SUAVIZACAO, "antecedencia_minima": config.ANTECEDENCIA_MINIMA,
                       "antecedencia_maxima": config.ANTECEDENCIA_MAXIMA, "teto_rul": config.TETO_RUL,
                       "janela": config.JANELA},
        "motores": {"total": int(len(motores)), "historico": int((motores["fabrica"] == "f0").sum()),
                    "ao_vivo": int(len(ao_vivo)), "ao_vivo_falharam": int(len(falhos)),
                    "por_fabrica": motores.groupby("fabrica").size().to_dict()},
        "modelos": modelos,
        "modelo_final": {"versao": producao["versao"], "motores_no_treino": producao["motores_no_treino"],
                         "metricas": producao["metricas"], "importancia_sensor": producao["importancia_sensor"],
                         "importancia_feature_top10": dict(list(producao["importancia_feature"].items())[:10])},
        "acoes": {
            "total": int(len(acoes_df)), A_TEMPO: contagem.get(A_TEMPO, 0), CEDO_DEMAIS: contagem.get(CEDO_DEMAIS, 0),
            TARDE: contagem.get(TARDE, 0), "sem_alerta": int(acoes_df["ciclo_alerta"].isna().sum()),
            "antecedencia_media": float(antecedencias.mean()), "antecedencia_mediana": float(antecedencias.median()),
            "antecedencia_min": float(antecedencias.min()), "antecedencia_max": float(antecedencias.max()),
            "comandos_confirmados_pelo_gateway": int(acoes_df["manutencao_agendada_no_gateway"].sum()),
            "alerta_antes_da_falha_real": int(acoes_df["alerta_antes_da_falha_real"].sum()),
            "a_tempo_em_ciclos_mas_depois_da_falha_real": int(((acoes_df["classe"] == A_TEMPO)
                                                               & ~acoes_df["alerta_antes_da_falha_real"]).sum()),
            "folga_real_s_mediana": float(acoes_df["folga_real_s"].median()),
            "folga_real_s_min": float(acoes_df["folga_real_s"].min()),
        },
        "erro_producao": erro_prod,
        "sistema": sistema,
    }
    salvar_json("simulacao.json", resultado)
    pd.DataFrame(modelos).to_csv(RESULTADOS / "modelos.csv", index=False)

    # --- gráficos -----------------------------------------------------------
    graf_comparacao(offline_ref)
    graf_curva(modelos, offline_ref)
    graf_rul(pred_av, acoes_df)
    graf_antecedencia(acoes_df)
    graf_importancia(producao["importancia_sensor"])
    graf_vazao(por_seg, d["eventos_gateway"])
    print(json.dumps({k: resultado[k] for k in ("acoes", "erro_producao")}, indent=1, default=str)[:1500])
    print(f"Pronto. Métricas em {RESULTADOS} e gráficos em {FIGURAS}")


def graf_comparacao(ref: dict) -> None:
    nomes = {"media": "RUL médio", "ridge": "Ridge", "lightgbm": "LightGBM"}
    fig, eixos = plt.subplots(1, 2, figsize=(6.4, 2.2))
    for eixo, chave, titulo, fmt in ((eixos[0], "rmse", "RMSE (ciclos)", "{:.1f}"),
                                     (eixos[1], "score_nasa", "Score NASA", "{:,.0f}")):
        valores = [ref["modelos"][k]["teste"][chave] for k in nomes]
        barras = eixo.barh(list(nomes.values()), valores, color=AZUL, height=0.55)
        eixo.bar_label(barras, [fmt.format(v).replace(",", "X").replace(".", ",").replace("X", ".") for v in valores], padding=3, color=TEXTO, fontsize=8)
        eixo.set_title(titulo, loc="left")
        eixo.invert_yaxis()
        eixo.grid(axis="y", visible=False)
        eixo.set_xlim(0, max(valores) * 1.25)
        if chave == "score_nasa":
            eixo.set_xscale("log")
            eixo.set_xlim(50, max(valores) * 4)
            eixo.set_title("Score NASA (escala log)", loc="left")
    fig.tight_layout()
    fig.savefig(FIGURAS / "comparacao_modelos.png")
    plt.close(fig)


def graf_curva(modelos: list[dict], ref: dict) -> None:
    fig, eixo = plt.subplots(figsize=(6.4, 2.6))
    curva = ref["curva_aprendizado"]
    eixo.plot([c["motores"] for c in curva], [c["rmse"] for c in curva], color=LARANJA, linestyle="--",
              marker="s", markersize=4, label="Referência offline (mesmos motores, fora do Docker)")
    x = [m["motores_no_treino"] for m in modelos]
    y = [m["rmse"] for m in modelos]
    eixo.plot(x, y, color=AZUL, marker="o", markersize=5, label="Versões treinadas na simulação")
    for m in modelos:
        if not m["promovido"]:
            eixo.plot(m["motores_no_treino"], m["rmse"], marker="o", markersize=9, markerfacecolor="white",
                      markeredgecolor=AZUL, linestyle="none")
        eixo.annotate(f"v{m['versao']}", (m["motores_no_treino"], m["rmse"]), textcoords="offset points",
                      xytext=(0, 7), ha="center", fontsize=7, color=TEXTO2)
    eixo.plot([], [], marker="o", markersize=7, markerfacecolor="white", markeredgecolor=AZUL, linestyle="none",
              label="Versão rejeitada (não superou a produção)")
    eixo.set_xlabel("motores falhos usados no treino")
    eixo.set_ylabel("RMSE na validação fixa")
    eixo.legend(loc="upper right", fontsize=7)
    eixo.set_ylim(min(y + [c["rmse"] for c in curva]) - 1, max(y + [c["rmse"] for c in curva]) + 1.5)
    fig.savefig(FIGURAS / "curva_aprendizado.png")
    plt.close(fig)


def graf_rul(pred_av: pd.DataFrame, acoes: pd.DataFrame) -> None:
    # um motor de cada classe (quando houver) + o de maior vida, para mostrar casos diferentes
    escolhidos: list[str] = []
    for classe in (A_TEMPO, CEDO_DEMAIS, TARDE):
        sub = acoes[acoes["classe"] == classe]
        if len(sub):
            escolhidos.append(sub.sort_values("ciclo_falha").iloc[len(sub) // 2]["motor"])
    for m in acoes.sort_values("ciclo_falha", ascending=False)["motor"]:
        if len(escolhidos) >= 4:
            break
        if m not in escolhidos:
            escolhidos.append(m)
    fig, eixos = plt.subplots(1, len(escolhidos), figsize=(6.6, 2.1), sharey=True)
    for eixo, motor in zip(np.atleast_1d(eixos), escolhidos, strict=False):
        g = pred_av[pred_av["motor"] == motor].sort_values("ciclo")
        a = acoes[acoes["motor"] == motor].iloc[0]
        eixo.plot(g["ciclo"], g["rul_real_teto"], color=TEXTO2, linewidth=1.5, label="RUL real (teto 125)")
        eixo.plot(g["ciclo"], g["rul_previsto"], color=AZUL, label="RUL previsto")
        eixo.axhline(config.LIMITE_ALERTA, color=CRITICO, linewidth=1, linestyle=":")
        if pd.notna(a["ciclo_alerta"]):
            eixo.axvline(a["ciclo_alerta"], color=LARANJA, linewidth=1.2, linestyle="--", label="1º alerta")
        eixo.set_title(f"{motor}: {a['classe']}", fontsize=8, loc="left")
        eixo.set_xlabel("ciclo")
    np.atleast_1d(eixos)[0].set_ylabel("RUL (ciclos)")
    alcas, rotulos = np.atleast_1d(eixos)[0].get_legend_handles_labels()
    fig.legend(alcas, rotulos, loc="upper center", ncol=3, fontsize=7, bbox_to_anchor=(0.5, 1.1))
    fig.tight_layout()
    fig.savefig(FIGURAS / "rul_motores.png")
    plt.close(fig)


def graf_antecedencia(acoes: pd.DataFrame) -> None:
    fig, eixo = plt.subplots(figsize=(6.4, 2.2))
    ant = acoes["antecedencia"].dropna()
    maximo = max(ant.max() + 10, config.ANTECEDENCIA_MAXIMA + 20)
    faixas = [(-5, config.ANTECEDENCIA_MINIMA, CRITICO, TARDE), (config.ANTECEDENCIA_MINIMA, config.ANTECEDENCIA_MAXIMA, BOM, A_TEMPO),
              (config.ANTECEDENCIA_MAXIMA, maximo, ALERTA, CEDO_DEMAIS)]
    contagem = Counter(acoes["classe"])
    for ini, fim, cor, nome in faixas:
        eixo.axvspan(ini, fim, color=cor, alpha=0.12, linewidth=0)
        eixo.text((ini + fim) / 2, 1.02, f"{nome}: {contagem.get(nome, 0)}", transform=eixo.get_xaxis_transform(),
                  ha="center", va="bottom", fontsize=8, color=TEXTO)
    eixo.hist(ant, bins=np.arange(-5, maximo + 5, 5), color=AZUL, edgecolor="white", linewidth=1)
    eixo.set_xlim(-5, maximo)
    eixo.set_xlabel("antecedência do 1º alerta (ciclo da falha − ciclo do alerta)")
    eixo.set_ylabel("motores")
    fig.savefig(FIGURAS / "antecedencia_alertas.png")
    plt.close(fig)


def graf_importancia(imp: dict[str, float]) -> None:
    fig, eixo = plt.subplots(figsize=(3.2, 2.8))
    itens = list(imp.items())[::-1]
    barras = eixo.barh([k for k, _ in itens], [v for _, v in itens], color=AZUL, height=0.6)
    eixo.bar_label(barras, [f"{v:.0%}" for _, v in itens], padding=2, fontsize=7, color=TEXTO)
    eixo.grid(axis="y", visible=False)
    eixo.set_xlabel("importância (ganho, soma das 4 features)")
    eixo.set_xlim(0, max(imp.values()) * 1.25)
    fig.savefig(FIGURAS / "importancia_sensores.png")
    plt.close(fig)


def graf_vazao(por_seg: pd.Series, eventos: list[dict]) -> None:
    fig, eixo = plt.subplots(figsize=(6.4, 2.0))
    inicio = por_seg.index.min()
    minutos = (por_seg.index - inicio).total_seconds() / 60
    suave = por_seg.rolling(10, min_periods=1).mean()
    eixo.plot(minutos, suave.values, color=AZUL, linewidth=1.5)
    eixo.set_yscale("symlog", linthresh=50)
    # janelas em que um gateway ficou fora do ar (LWT "offline" até o próximo "online")
    abertos: dict[str, float] = {}
    altura = 0.95
    for e in sorted(eventos, key=lambda e: e["ts"]):
        t = (pd.Timestamp(e["ts"]) - inicio).total_seconds() / 60
        if e["status"] == "offline":
            abertos[e["fabrica"]] = t
        elif e["fabrica"] in abertos:
            t0 = abertos.pop(e["fabrica"])
            if t - t0 > 0.1:
                eixo.axvspan(t0, t, color=CRITICO, alpha=0.15, linewidth=0)
                eixo.annotate(f"{e['fabrica']} fora do ar", (t, altura), xycoords=("data", "axes fraction"),
                              fontsize=7, color=TEXTO2, xytext=(3, 0), textcoords="offset points", va="top")
                altura -= 0.12
    eixo.set_xlabel("minutos desde o início")
    eixo.set_ylabel("leituras/s (média 10 s)")
    fig.savefig(FIGURAS / "vazao.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
