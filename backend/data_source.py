import pandas as pd
from pathlib import Path
from functools import lru_cache
from calendar import monthrange

EXCEL_PATH = Path(__file__).parent.parent / "data" / "massa_de_dados_performance_comercial.xlsx"

PRIORITY_CATEGORIES = ["Whisky", "Rum", "Energético"]

MESES_PT = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]


def _faixa_cliente(valor):
    # Réplica literal da medida FAIXA do PBIX (ver memória dax-metrics-performance-comercial),
    # incluindo o buraco de borda em exatamente 10000 (cai em SEM FAIXA, não em FAIXA 4).
    if 300 <= valor < 1500:
        return "FAIXA 1"
    if 1500 <= valor < 5000:
        return "FAIXA 2"
    if 5000 <= valor < 10000:
        return "FAIXA 3"
    if valor > 10000:
        return "FAIXA 4"
    return "SEM FAIXA"


@lru_cache
def get_dados():
    xl = pd.ExcelFile(EXCEL_PATH)
    return {
        "filial": xl.parse("Filial"),
        "gerente": xl.parse("Gerente"),
        "supervisor": xl.parse("Supervisor"),
        "rca": xl.parse("RCA"),
        "clientes": xl.parse("Clientes"),
        "produto": xl.parse("Produto"),
        "vendas": xl.parse("Vendas"),
        "metas": xl.parse("Metas"),
    }


def _rcas_do_supervisor(dados, cod_supervisor):
    rca = dados["rca"]
    return rca[rca["CODSUPERVISOR"] == cod_supervisor]["CODRCA"].tolist()


def _meta_mensal_rca(dados, cod_rca, ano, mes, coluna="FATURAMENTO"):
    metas = dados["metas"]
    linha = metas[
        (metas["CODRCA"] == cod_rca)
        & (metas["DATA"].dt.year == ano)
        & (metas["DATA"].dt.month == mes)
    ]
    return float(linha[coluna].sum())


def _meta_dia_rca(dados, cod_rca, data, coluna="FATURAMENTO"):
    # Mock data has no 'Metas Diárias' table (real daily goal source per DAX).
    # Placeholder: monthly Metas.FATURAMENTO / dias corridos do mês. Trocar por
    # 'Metas Diárias'[Meta do Dia] quando o banco real conectar.
    dias_no_mes = monthrange(data.year, data.month)[1]
    meta_mensal = _meta_mensal_rca(dados, cod_rca, data.year, data.month, coluna)
    return meta_mensal / dias_no_mes


def _carteira_dia_rca(dados, cod_rca):
    # Mock data has no 'Dia de Visita' table (real route-schedule source per DAX).
    # Placeholder: toda a carteira ativa do RCA conta como "prevista hoje".
    # Trocar pela agenda real de visita por dia da semana quando o banco conectar.
    clientes = dados["clientes"]
    ativos = clientes[(clientes["CODRCA"] == cod_rca) & (clientes["STATUS"] == "ATIVO")]
    return ativos["CODCLI"].tolist()


def _vendas_do_dia_rca(dados, cod_rca, data):
    vendas = dados["vendas"]
    return vendas[(vendas["CODRCA"] == cod_rca) & (vendas["DATA"] == pd.Timestamp(data))]


def _faturamento_por_categoria(vendas_dia):
    if vendas_dia.empty:
        return {}
    soma = vendas_dia.groupby("GRUPO")["VLVENDALIQUIDA"].sum()
    return {k: float(v) for k, v in soma.items()}


def get_data_mais_recente():
    # Preferir uma data cujo mês também tenha linha em Metas (mock só cobre
    # mar-jun/2026, enquanto Vendas vai até julho) pra não cair em meta zerada.
    dados = get_dados()
    meses_com_meta = set(zip(dados["metas"]["DATA"].dt.year, dados["metas"]["DATA"].dt.month))
    vendas_datas = dados["vendas"]["DATA"].dt.date
    validas = [d for d in vendas_datas if (d.year, d.month) in meses_com_meta]
    return max(validas) if validas else vendas_datas.max()


def get_diario(data):
    dados = get_dados()
    supervisores = dados["supervisor"]

    equipes = []
    total = {
        "carteira_dia": 0,
        "cobertura_dia": 0,
        "meta_faturamento_dia": 0.0,
        "realizado_faturamento_dia": 0.0,
        "faturamento_por_categoria": {},
        "kpi_prioritario_realizado": 0.0,
        "kpi_prioritario_meta": 0.0,
    }

    for _, sup in supervisores.iterrows():
        cod_sup = sup["CODSUPERVISOR"]
        rcas = _rcas_do_supervisor(dados, cod_sup)

        carteira = set()
        cobertos = set()
        meta_dia = 0.0
        realizado_dia = 0.0
        kpi_meta_dia = 0.0
        fat_categoria = {}
        vendas_equipe = []

        for cod_rca in rcas:
            carteira.update(_carteira_dia_rca(dados, cod_rca))
            meta_dia += _meta_dia_rca(dados, cod_rca, data)
            kpi_meta_dia += _meta_dia_rca(dados, cod_rca, data, coluna="CATEGORIAS")
            vendas_dia = _vendas_do_dia_rca(dados, cod_rca, data)
            vendas_equipe.append(vendas_dia)
            realizado_dia += float(vendas_dia["VLVENDALIQUIDA"].sum())
            cobertos.update(vendas_dia["CODCLI"].tolist())

        vendas_equipe_df = pd.concat(vendas_equipe) if vendas_equipe else pd.DataFrame()
        fat_categoria = _faturamento_por_categoria(vendas_equipe_df)
        kpi_realizado = float(
            vendas_equipe_df[vendas_equipe_df["GRUPO"].isin(PRIORITY_CATEGORIES)]["VLVENDALIQUIDA"].sum()
        ) if not vendas_equipe_df.empty else 0.0

        equipe = {
            "supervisor": sup["SUPERVISOR"],
            "carteira_dia": len(carteira),
            "cobertura_dia": len(cobertos),
            "cobertura_pct": (len(cobertos) / len(carteira)) if carteira else 0.0,
            "meta_faturamento_dia": round(meta_dia, 2),
            "realizado_faturamento_dia": round(realizado_dia, 2),
            "faturamento_por_categoria": fat_categoria,
            "kpi_prioritario_realizado": round(kpi_realizado, 2),
            "kpi_prioritario_meta": round(kpi_meta_dia, 2),
        }
        equipes.append(equipe)

        total["carteira_dia"] += len(carteira)
        total["cobertura_dia"] += len(cobertos)
        total["meta_faturamento_dia"] += meta_dia
        total["realizado_faturamento_dia"] += realizado_dia
        total["kpi_prioritario_realizado"] += kpi_realizado
        total["kpi_prioritario_meta"] += kpi_meta_dia
        for cat, val in fat_categoria.items():
            total["faturamento_por_categoria"][cat] = total["faturamento_por_categoria"].get(cat, 0.0) + val

    total["meta_faturamento_dia"] = round(total["meta_faturamento_dia"], 2)
    total["realizado_faturamento_dia"] = round(total["realizado_faturamento_dia"], 2)
    total["kpi_prioritario_realizado"] = round(total["kpi_prioritario_realizado"], 2)
    total["kpi_prioritario_meta"] = round(total["kpi_prioritario_meta"], 2)
    total["cobertura_pct"] = (total["cobertura_dia"] / total["carteira_dia"]) if total["carteira_dia"] else 0.0

    return {
        "data": data.isoformat(),
        "equipes": equipes,
        "total_geral": total,
    }


def get_meses_disponiveis():
    dados = get_dados()
    meses = sorted(set(zip(dados["metas"]["DATA"].dt.year, dados["metas"]["DATA"].dt.month)))
    return [{"ano": a, "mes": m} for a, m in meses]


def get_mensal(ano, mes):
    dados = get_dados()
    vendas = dados["vendas"]
    supervisores = dados["supervisor"]

    vendas_mes = vendas[(vendas["DATA"].dt.year == ano) & (vendas["DATA"].dt.month == mes)]
    dias_no_mes = monthrange(ano, mes)[1]
    dias = list(range(1, dias_no_mes + 1))

    cobertura_dia = []
    faturamento_dia = []
    venda_por_classe_dia = {}
    for dia in dias:
        vendas_do_dia = vendas_mes[vendas_mes["DATA"].dt.day == dia]
        cobertura_dia.append(int(vendas_do_dia["CODCLI"].nunique()))
        faturamento_dia.append(round(float(vendas_do_dia["VLVENDALIQUIDA"].sum()), 2))
        for categoria, valor in _faturamento_por_categoria(vendas_do_dia).items():
            venda_por_classe_dia.setdefault(categoria, [0.0] * dias_no_mes)
            venda_por_classe_dia[categoria][dia - 1] = round(valor, 2)

    por_supervisor = []
    total_meta = 0.0
    total_realizado = 0.0
    for _, sup in supervisores.iterrows():
        cod_sup = sup["CODSUPERVISOR"]
        rcas = _rcas_do_supervisor(dados, cod_sup)
        meta_mensal = sum(_meta_mensal_rca(dados, r, ano, mes) for r in rcas)
        realizado_mensal = float(vendas_mes[vendas_mes["CODRCA"].isin(rcas)]["VLVENDALIQUIDA"].sum())
        por_supervisor.append({
            "supervisor": sup["SUPERVISOR"],
            "meta_mensal": round(meta_mensal, 2),
            "realizado_mensal": round(realizado_mensal, 2),
        })
        total_meta += meta_mensal
        total_realizado += realizado_mensal

    return {
        "ano": ano,
        "mes": mes,
        "dias": dias,
        "evolucao": {
            "cobertura": cobertura_dia,
            "faturamento": faturamento_dia,
            "venda_por_classe": venda_por_classe_dia,
        },
        "por_supervisor": por_supervisor,
        "total_geral": {
            "meta_mensal": round(total_meta, 2),
            "realizado_mensal": round(total_realizado, 2),
        },
    }


def get_anos_disponiveis():
    dados = get_dados()
    return sorted(dados["vendas"]["DATA"].dt.year.unique().tolist())


def get_anual(ano):
    dados = get_dados()
    vendas = dados["vendas"].copy()
    metas = dados["metas"]

    vendas_ano = vendas[vendas["DATA"].dt.year == ano]
    vendas_ano_anterior = vendas[vendas["DATA"].dt.year == ano - 1]

    venda_por_categoria_mensal = {}
    for mes in range(1, 13):
        vendas_mes = vendas_ano[vendas_ano["DATA"].dt.month == mes]
        for categoria, valor in _faturamento_por_categoria(vendas_mes).items():
            venda_por_categoria_mensal.setdefault(categoria, [0.0] * 12)
            venda_por_categoria_mensal[categoria][mes - 1] = round(valor, 2)

    faturamento_atual = [0.0] * 12
    faturamento_meta = [0.0] * 12
    for mes in range(1, 13):
        faturamento_atual[mes - 1] = round(
            float(vendas_ano[vendas_ano["DATA"].dt.month == mes]["VLVENDALIQUIDA"].sum()), 2
        )
        meta_mes = metas[(metas["DATA"].dt.year == ano) & (metas["DATA"].dt.month == mes)]
        faturamento_meta[mes - 1] = round(float(meta_mes["FATURAMENTO"].sum()), 2)

    tem_dado_ano_anterior = not vendas_ano_anterior.empty
    faturamento_ano_anterior = [0.0] * 12
    if tem_dado_ano_anterior:
        for mes in range(1, 13):
            faturamento_ano_anterior[mes - 1] = round(
                float(vendas_ano_anterior[vendas_ano_anterior["DATA"].dt.month == mes]["VLVENDALIQUIDA"].sum()), 2
            )

    faixas_ordem = ["FAIXA 1", "FAIXA 2", "FAIXA 3", "FAIXA 4", "SEM FAIXA"]
    venda_por_faixa_mensal = {f: [0.0] * 12 for f in faixas_ordem}
    for mes in range(1, 13):
        vendas_mes = vendas_ano[vendas_ano["DATA"].dt.month == mes]
        if vendas_mes.empty:
            continue
        por_cliente = vendas_mes.groupby("CODCLI")["VLVENDALIQUIDA"].sum()
        for valor_cliente in por_cliente:
            faixa = _faixa_cliente(valor_cliente)
            venda_por_faixa_mensal[faixa][mes - 1] += round(float(valor_cliente), 2)

    return {
        "ano": ano,
        "meses": MESES_PT,
        "venda_por_categoria_mensal": venda_por_categoria_mensal,
        "faturamento_mensal": {
            "atual": faturamento_atual,
            "meta": faturamento_meta,
            "ano_anterior": faturamento_ano_anterior if tem_dado_ano_anterior else None,
        },
        "venda_por_faixa_mensal": venda_por_faixa_mensal,
    }
