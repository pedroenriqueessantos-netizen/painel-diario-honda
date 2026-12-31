#!/usr/bin/env python3
"""Coleta do Painel das Marcas (Grupo Cometa, Free Shop, Instituto e Nelore). Só Instagram, pela API da Meta.

Usa as mesmas funções do coletar.py e grava em data/ ao lado do index.html deste painel.
"""
import re
import sys
import unicodedata
import urllib.parse
from datetime import datetime, timezone

import coletar as base

CONFIG = base.CONFIG
MARCAS = CONFIG["unidades"]


def simples(texto):
    sem_acento = "".join(ch for ch in unicodedata.normalize("NFD", texto or "") if unicodedata.category(ch) != "Mn")
    return " ".join(sem_acento.lower().split())


def tem_termo(termo, texto):
    """'natal' acha a palavra inteira (e o plural com s); 'doac*' acha qualquer palavra que comece assim."""
    fim = "" if termo.endswith("*") else r"s?(?!\w)"
    return re.search(r"(?<!\w)" + re.escape(simples(termo.rstrip("*"))) + fim, texto)


def tema_de(legenda, temas):
    """Primeiro tema da lista com um termo na legenda."""
    texto = simples(legenda)
    return next((nome for nome, termos in temas.items() if any(tem_termo(t, texto) for t in termos)), "Outros")


def coletar_perfis():
    """Foto de perfil de cada marca. É enfeite: se falhar, a página usa a inicial do nome."""
    pasta = base.DADOS / "perfil"
    pasta.mkdir(parents=True, exist_ok=True)
    for m in MARCAS:
        try:
            r = base.http_json(f"{base.GRAPH}/{base.IG_USER_ID}?" + urllib.parse.urlencode(
                {"fields": f"business_discovery.username({m['instagram']}){{profile_picture_url}}",
                 "access_token": base.META_TOKEN}))
            base.salvar_capa(r["business_discovery"]["profile_picture_url"], pasta / f"{m['id']}.jpg")
        except Exception as e:
            print(f"[aviso] foto de @{m['instagram']}: {type(e).__name__}", file=sys.stderr)


def main():
    if not base.META_TOKEN:
        sys.exit("Falta o segredo META_TOKEN.")
    agora = datetime.now(timezone.utc)
    base.DADOS.mkdir(parents=True, exist_ok=True)
    base.DIAS_DESTAQUE = 28
    base.APIFY_TOKEN = ""  # este painel nunca usa o Apify
    base.CONFIG = {**CONFIG, "unidades": [{**m, "uf": m["id"]} for m in MARCAS]}  # 5 capas para cada marca
    if base.ler_json("meta.json", {}).get("amostra"):  # nunca misturar exemplo com dado real
        for nome in ("instagram.json", "meta.json"):
            (base.DADOS / nome).unlink(missing_ok=True)

    todos_temas = {}
    original = base.post_da_meta

    def post_com_legenda(m):
        todos_temas[m["id"]] = m.get("caption") or ""
        return original(m)

    base.post_da_meta = post_com_legenda
    ig, ok = base.coletar_instagram(agora)
    if not ok:
        sys.exit("Nenhum perfil foi coletado.")
    for m in MARCAS:
        for p in ig.get(m["instagram"], {}).get("posts", []):
            if p["id"] in todos_temas:
                p["tema"] = tema_de(todos_temas[p["id"]], m["temas"])
    try:
        base.coletar_capas(ig, agora)
    except Exception as e:
        print(f"[aviso] capas: {type(e).__name__}", file=sys.stderr)
    coletar_perfis()
    base.gravar_json("instagram.json", ig)
    base.gravar_json("meta.json", {
        "atualizado_em": agora.isoformat(), "fuso": CONFIG["fuso"], "amostra": False,
        "marcas": [{k: m[k] for k in ("id", "nome", "instagram", "pergunta")} for m in MARCAS]})


if __name__ == "__main__":
    main()
