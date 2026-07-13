from datetime import date

from flask import Flask, jsonify, request
from flask_cors import CORS

from data_source import (
    get_diario,
    get_data_mais_recente,
    get_mensal,
    get_meses_disponiveis,
    get_anual,
    get_anos_disponiveis,
)

app = Flask(__name__)
CORS(app)  # aberto pra qualquer origem em dev; restringir ao domínio do sistema do cliente antes de ir pra produção


@app.get("/api/diario")
def diario():
    data_param = request.args.get("data")
    if data_param:
        data = date.fromisoformat(data_param)
    else:
        data = get_data_mais_recente()
    return jsonify(get_diario(data))


@app.get("/api/mensal")
def mensal():
    ano_param = request.args.get("ano")
    mes_param = request.args.get("mes")
    if ano_param and mes_param:
        ano, mes = int(ano_param), int(mes_param)
    else:
        ultimo = get_meses_disponiveis()[-1]
        ano, mes = ultimo["ano"], ultimo["mes"]
    return jsonify(get_mensal(ano, mes))


@app.get("/api/anual")
def anual():
    ano_param = request.args.get("ano")
    ano = int(ano_param) if ano_param else get_anos_disponiveis()[-1]
    return jsonify(get_anual(ano))


if __name__ == "__main__":
    app.run(debug=True, port=5000)
