#!/usr/bin/env python3
"""Gera dados de EXEMPLO (amostra: true) para ver o painel antes da primeira coleta real."""
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent.parent
CONFIG = json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))
FUSO = ZoneInfo(CONFIG["fuso"])
random.seed(14)
agora = datetime.now(FUSO).replace(hour=7, minute=2, second=0, microsecond=0)
hoje = agora.date()
utc = agora.astimezone(timezone.utc)
ig, gg = {}, {}
for i, u in enumerate(CONFIG["unidades"]):
    ritmo = random.choice([.35, .7, 1, 1.3, 1.8])
    parada = random.choice([0, 0, 0, 0, 2, 5])  # dias sem postar até ontem
    posts = []
    for d in range(1 + parada, 61):
        for k in range(sum(random.random() < ritmo / 4 for _ in range(4))):
            ts = datetime(*(hoje - timedelta(days=d)).timetuple()[:3], 9 + 3 * k, random.randint(0, 59), tzinfo=FUSO)
            posts.append({"id": f"{i}-{d}-{k}", "ts": ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000"),
                          "tipo": random.choice(["FEED", "REELS"]), "link": "", "curtidas": random.randint(5, 160),
                          "comentarios": random.randint(0, 20), "legenda": "Legenda de exemplo"})
    posts.sort(key=lambda p: p["ts"], reverse=True)
    seg, passo = random.randint(20, 160) * 100, random.randint(-1, 9)
    ig[u["instagram"]] = {"nome": u["nome"], "seguidores": seg,
                          "seguidores_hist": [{"data": (hoje - timedelta(days=d)).isoformat(), "seguidores": seg - d * passo}
                                              for d in range(35, -1, -1)],
                          "posts": posts, "coletado_em": utc.isoformat()}
    total, nota, hist = random.randint(90, 900), random.choice([4.4, 4.6, 4.7, 4.8, 4.9]), []
    avals = []
    for d in range(45, -1, -1):
        novas = random.choice([0, 0, 0, 1, 1, 2])
        total += novas
        for k in range(novas):
            avals.append({"id": f"{i}-{d}-{k}", "estrelas": random.choice([5] * 12 + [4] * 3 + [3, 2, 1]),
                          "ts": (utc - timedelta(days=d, hours=10 + k)).isoformat()})
        hist.append({"data": (hoje - timedelta(days=d)).isoformat(),
                     "nota": round(nota - (.1 if d > 20 and i % 4 == 0 else 0), 1), "total": total})
    gg[u["id"]] = {"nome_google": "Honda Cometa Motocenter " + u["nome"], "link_maps": "", "historico": hist,
                   "avaliacoes": avals[::-1]}
meta = {"atualizado_em": utc.isoformat(), "fuso": CONFIG["fuso"], "amostra": True, "instagram_ok": True,
        "google_ok": True, "unidades": [{k: u[k] for k in ("id", "nome", "cidade", "uf", "marca", "instagram")}
                                        for u in CONFIG["unidades"]]}
(RAIZ / "data").mkdir(exist_ok=True)
for nome, obj in (("instagram", ig), ("google", gg), ("meta", meta)):
    (RAIZ / "data" / f"{nome}.json").write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
