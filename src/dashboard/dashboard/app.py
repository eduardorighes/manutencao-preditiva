"""Dashboard Streamlit (somente leitura no MongoDB).

Telas: Frota, Motor, Alertas e ordens, Modelo e Sistema. Atualiza sozinho a cada 5 s.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from comum import config
from comum.mongo import conectar

st.set_page_config(page_title="Manutenção preditiva", page_icon="🛠️", layout="wide")


@st.cache_resource
def banco():
    return conectar("dashboard", tentativas=5)


db = banco()


def semaforo(rul: float | None) -> str:
    if rul is None or pd.isna(rul):
        return "⚪ sem previsão"
    if rul > config.SEMAFORO_VERDE:
        return "🟢 verde"
    if rul >= config.SEMAFORO_AMARELO:
        return "🟡 amarelo"
    return "🔴 vermelho"


def ultimas_predicoes() -> pd.DataFrame:
    dados = list(db.predicoes.aggregate([
        {"$sort": {"motor": 1, "ciclo": -1}},
        {"$group": {"_id": "$motor", "rul_previsto": {"$first": "$rul_previsto"},
                    "ciclo_predicao": {"$first": "$ciclo"}, "modelo_versao": {"$first": "$modelo_versao"}}},
    ]))
    return pd.DataFrame(dados).rename(columns={"_id": "motor"}) if dados else pd.DataFrame(
        columns=["motor", "rul_previsto", "ciclo_predicao", "modelo_versao"])


# --- telas -----------------------------------------------------------------
def tela_frota() -> None:
    motores = pd.DataFrame(list(db.motores.find()))
    if motores.empty:
        st.info("Nenhum motor recebido ainda. Aguarde os gateways começarem a publicar.")
        return
    motores = motores.rename(columns={"_id": "motor"})
    pred = ultimas_predicoes()
    alertados = {a["motor"] for a in db.alertas.find({}, {"motor": 1})}
    df = motores.merge(pred, on="motor", how="left")
    df["semáforo"] = df["rul_previsto"].map(semaforo)
    df["manutenção agendada"] = df["motor"].isin(alertados)
    producao = db.modelos.find_one({"status": "producao"}, sort=[("versao", -1)])

    c = st.columns(5)
    c[0].metric("Motores operando", int((df["status"] == "operando").sum()))
    c[1].metric("Motores que falharam", int((df["status"] == "falhou").sum()))
    c[2].metric("Alertas", db.alertas.count_documents({}))
    c[3].metric("Em risco (🔴)", int(((df["status"] == "operando") & (df["rul_previsto"] < config.SEMAFORO_AMARELO)).sum()))
    c[4].metric("Modelo em produção", f"v{producao['versao']}" if producao else "—")

    so_operando = st.toggle("Mostrar só motores em operação", value=True)
    vis = df[df["status"] == "operando"] if so_operando else df
    vis = vis.sort_values("rul_previsto", na_position="last")
    colunas = ["motor", "fabrica", "status", "ciclo_atual", "rul_previsto", "semáforo",
               "manutenção agendada", "modelo_versao"]
    st.dataframe(
        vis[[c for c in colunas if c in vis.columns]], hide_index=True, width="stretch",
        column_config={
            "rul_previsto": st.column_config.NumberColumn("RUL previsto (ciclos)", format="%.1f"),
            "ciclo_atual": "ciclo atual", "fabrica": "fábrica", "modelo_versao": "versão do modelo",
        },
    )


def tela_motor() -> None:
    ids = sorted(m["_id"] for m in db.motores.find({}, {"_id": 1}))
    if not ids:
        st.info("Nenhum motor ainda.")
        return
    padrao = st.session_state.get("motor_escolhido", st.query_params.get("motor", ids[0]))
    motor = st.selectbox("Motor", ids, index=ids.index(padrao) if padrao in ids else 0, key="motor_escolhido")
    info = db.motores.find_one({"_id": motor})
    leituras = pd.DataFrame([{"ciclo": d["ciclo"], **d["sensores"]} for d in
                             db.leituras.find({"motor": motor}, {"ciclo": 1, "sensores": 1}).sort("ciclo", 1)])
    pred = pd.DataFrame(list(db.predicoes.find({"motor": motor}, {"_id": 0, "ciclo": 1, "rul_previsto": 1,
                                                                   "modelo_versao": 1}).sort("ciclo", 1)))
    alerta = db.alertas.find_one({"motor": motor})
    c = st.columns(4)
    c[0].metric("Status", info.get("status", "?"))
    c[1].metric("Ciclo atual", info.get("ciclo_atual", "—"))
    c[2].metric("RUL previsto", f"{pred['rul_previsto'].iloc[-1]:.1f}" if not pred.empty else "—")
    c[3].metric("Primeiro alerta", f"ciclo {alerta['ciclo']}" if alerta else "nenhum")

    st.subheader("RUL previsto × real")
    if pred.empty:
        st.caption("Ainda sem previsões (a janela precisa de 30 ciclos e de um modelo em produção).")
    else:
        curvas = pred.rename(columns={"rul_previsto": "valor"}).assign(série="RUL previsto")[["ciclo", "valor", "série"]]
        if info.get("status") == "falhou":
            real = pd.DataFrame({"ciclo": pred["ciclo"]})
            real["valor"] = (info["ciclo_falha"] - real["ciclo"]).clip(upper=config.TETO_RUL)
            curvas = pd.concat([curvas, real.assign(série="RUL real (teto 125)")])
        graf = alt.Chart(curvas).mark_line().encode(
            x=alt.X("ciclo:Q", title="ciclo"), y=alt.Y("valor:Q", title="RUL (ciclos)"),
            color=alt.Color("série:N", title=None))
        limite = alt.Chart(pd.DataFrame({"y": [config.LIMITE_ALERTA]})).mark_rule(strokeDash=[4, 4], color="red").encode(y="y:Q")
        st.altair_chart(graf + limite, width="stretch")

    st.subheader("Sensores")
    if not leituras.empty:
        escolhidos = st.multiselect("Sensores", config.SENSORES_UTEIS, default=["s4", "s11", "s12"])
        if escolhidos:
            longo = leituras.melt(id_vars="ciclo", value_vars=escolhidos, var_name="sensor", value_name="valor")
            graf = alt.Chart(longo).mark_line().encode(
                x="ciclo:Q", y=alt.Y("valor:Q", scale=alt.Scale(zero=False)), color="sensor:N",
                row=alt.Row("sensor:N", title=None)).properties(height=120).resolve_scale(y="independent")
            st.altair_chart(graf, width="stretch")


def tela_alertas() -> None:
    alertas = pd.DataFrame(list(db.alertas.find({}, {"_id": 0}).sort("ts", -1)))
    ordens = pd.DataFrame(list(db.ordens_manutencao.find({}, {"_id": 0}).sort("ts", -1)))
    st.subheader(f"Alertas ({len(alertas)})")
    if alertas.empty:
        st.info("Nenhum alerta até agora.")
    else:
        alertas["atrasado"] = alertas["atrasado"].map(lambda a: "⚠️ atrasado" if a else "no prazo")
        st.dataframe(alertas[["ts", "motor", "fabrica", "ciclo", "rul_previsto", "severidade", "atrasado",
                              "modelo_versao", "mensagem"]], hide_index=True, width="stretch",
                     column_config={"rul_previsto": st.column_config.NumberColumn(format="%.1f")})
    st.subheader(f"Ordens de manutenção ({len(ordens)})")
    if not ordens.empty:
        st.dataframe(ordens[["ts", "motor", "fabrica", "ciclo", "rul_previsto", "prioridade", "status", "atrasado"]],
                     hide_index=True, width="stretch",
                     column_config={"rul_previsto": st.column_config.NumberColumn(format="%.1f")})


def tela_modelo() -> None:
    modelos = list(db.modelos.find({}, {"importancia_feature": 0, "motores": 0}).sort("versao", 1))
    if not modelos:
        st.info("Nenhum modelo treinado ainda.")
        return
    producao = next((m for m in reversed(modelos) if m["status"] == "producao"), None)
    if producao:
        c = st.columns(4)
        c[0].metric("Versão em produção", f"v{producao['versao']}")
        c[1].metric("RMSE (validação fixa)", f"{producao['metricas']['rmse']:.2f}")
        c[2].metric("Score NASA", f"{producao['metricas']['score_nasa']:.0f}")
        c[3].metric("Motores no treino", producao["motores_no_treino"])
        st.caption(f"SHA-256: `{producao['sha256']}`")
    hist = pd.DataFrame([{
        "versão": m["versao"], "motores": m["motores_no_treino"], "RMSE": m["metricas"]["rmse"],
        "score NASA": m["metricas"]["score_nasa"], "RMSE CV": m["validacao_cruzada"]["rmse_medio"],
        "status": m["status"], "treinado em": m["treinado_em"],
    } for m in modelos])
    esq, dir_ = st.columns(2)
    with esq:
        st.subheader("Curva de aprendizado")
        st.altair_chart(alt.Chart(hist).mark_line(point=True).encode(
            x=alt.X("motores:Q", title="motores no treino"), y=alt.Y("RMSE:Q", scale=alt.Scale(zero=False)),
            tooltip=["versão", "RMSE", "status"]), width="stretch")
    with dir_:
        if producao:
            st.subheader("Importância dos sensores (ganho)")
            imp = pd.DataFrame(list(producao["importancia_sensor"].items()), columns=["sensor", "importância"])
            st.altair_chart(alt.Chart(imp).mark_bar().encode(
                x=alt.X("importância:Q", axis=alt.Axis(format="%")), y=alt.Y("sensor:N", sort="-x")), width="stretch")
    st.subheader("Histórico de versões")
    st.dataframe(hist, hide_index=True, width="stretch",
                 column_config={"RMSE": st.column_config.NumberColumn(format="%.2f"),
                                "score NASA": st.column_config.NumberColumn(format="%.0f"),
                                "RMSE CV": st.column_config.NumberColumn(format="%.2f")})
    eventos = pd.DataFrame(list(db.eventos_modelo.find({}, {"_id": 0}).sort("ts", -1).limit(20)))
    if not eventos.empty:
        st.subheader("Eventos da inferência (carga de modelos)")
        st.dataframe(eventos, hide_index=True, width="stretch")


def tela_sistema() -> None:
    agora = datetime.now(tz=UTC)
    inicio = agora - timedelta(minutes=10)
    por_janela = pd.DataFrame(list(db.leituras.aggregate([
        {"$match": {"ts_ingestao": {"$gte": inicio}}},
        {"$group": {"_id": {"$dateTrunc": {"date": "$ts_ingestao", "unit": "second", "binSize": 10}},
                    "n": {"$sum": 1}}},
        {"$sort": {"_id": 1}},
    ])))
    ultimo_min = db.leituras.count_documents({"ts_ingestao": {"$gte": agora - timedelta(seconds=60)}})
    lat = list(db.predicoes.aggregate([
        {"$match": {"ts_predicao": {"$gte": agora - timedelta(minutes=5)}, "atrasado": False}},
        {"$group": {"_id": None, "media": {"$avg": "$latencia_ms"},
                    "p95": {"$percentile": {"input": "$latencia_ms", "p": [0.95], "method": "approximate"}}}},
    ]))
    est = db.estatisticas.find_one({"_id": "ingestao"}) or {}
    c = st.columns(5)
    c[0].metric("Mensagens/s (último minuto)", f"{ultimo_min / 60:.1f}")
    c[1].metric("Latência média leitura→predição", f"{lat[0]['media']:.0f} ms" if lat else "—")
    c[2].metric("Latência p95", f"{lat[0]['p95'][0]:.0f} ms" if lat else "—")
    c[3].metric("Duplicadas descartadas", est.get("duplicadas", 0))
    c[4].metric("Mensagens recusadas", est.get("rejeitadas", 0))

    st.subheader("Gateways")
    gws = pd.DataFrame(list(db.gateways.find()))
    if not gws.empty:
        gws["situação"] = gws["status"].map(lambda s: "🟢 online" if s == "online" else "🔴 fora do ar")
        st.dataframe(gws.rename(columns={"_id": "fábrica", "ts": "última mudança"})[["fábrica", "situação", "última mudança"]],
                     hide_index=True, width="stretch")
    if not por_janela.empty:
        por_janela["mensagens/s"] = por_janela["n"] / 10
        st.subheader("Leituras gravadas por segundo (últimos 10 min)")
        st.altair_chart(alt.Chart(por_janela).mark_area(opacity=0.6).encode(
            x=alt.X("_id:T", title="horário"), y="mensagens/s:Q"), width="stretch")
    eventos = pd.DataFrame(list(db.eventos_gateway.find({}, {"_id": 0}).sort("ts", -1).limit(20)))
    if not eventos.empty:
        st.subheader("Eventos de conexão dos gateways")
        st.dataframe(eventos, hide_index=True, width="stretch")


TELAS = {"Frota": tela_frota, "Motor": tela_motor, "Alertas e ordens": tela_alertas,
         "Modelo": tela_modelo, "Sistema": tela_sistema}

st.sidebar.title("🛠️ Manutenção preditiva")
st.sidebar.caption("Motores turbofan (NASA C-MAPSS, FD001) — simulação IoT")
pedida = st.query_params.get("tela", "Frota")   # permite abrir uma tela direto pela URL
escolha = st.sidebar.radio("Tela", list(TELAS), index=list(TELAS).index(pedida) if pedida in TELAS else 0)
auto = st.sidebar.toggle("Atualizar a cada 5 s", value=True)
st.title(escolha)


@st.fragment(run_every=5 if auto else None)
def conteudo() -> None:
    TELAS[escolha]()


conteudo()
