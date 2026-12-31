#!/usr/bin/env python3
"""Coleta semanal do Painel Semanal Honda.

Adaptado do coletor do Painel Diário Cometa (4 rodas), de João Paulo Lima.

Instagram: API oficial da Meta (Business Discovery) -> posts de cada perfil com data/hora.
Google:    Google Places API (New) -> nota média e total de avaliações de cada perfil.

Variáveis de ambiente (Secrets do repositório no GitHub):
  META_TOKEN         token de acesso da Meta (de preferência usuário do sistema, sem expiração)
  IG_USER_ID         ID da conta de Instagram comercial ligada ao token (a "conta que consulta");
                     opcional: sem ele, é descoberto pelo token
  APIFY_TOKEN        token do Apify (Google e, sem a chave da Meta, também o Instagram)
  GOOGLE_PLACES_KEY  chave da Google Places API (New)

Sem dependências externas: só biblioteca padrão do Python 3.10+.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent.parent
DADOS = RAIZ / "data"
CONFIG = json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))
FUSO = ZoneInfo(CONFIG.get("fuso", "America/Cuiaba"))
DIAS_DESTAQUE = 7  # janela dos melhores posts
DIAS_GUARDADOS = 400  # quanto histórico de posts manter

META_TOKEN = os.environ.get("META_TOKEN", "").strip()
IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
APIFY_TOKEN = os.environ.get("APIFY_TOKEN", "").strip()
APIFY_ATOR = "compass~crawler-google-places"
ATOR_IG_PERFIL = "apify~instagram-profile-scraper"
ATOR_IG_POSTS = "apify~instagram-post-scraper"
GOOGLE_KEY = os.environ.get("GOOGLE_PLACES_KEY", "").strip()
GRAPH = f"https://graph.facebook.com/{CONFIG.get('graph_api_versao', 'v22.0')}"


def ler_json(nome, padrao):
    p = DADOS / nome
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"[aviso] {nome} corrompido, recomeçando", file=sys.stderr)
    return padrao


def gravar_json(nome, dados):
    DADOS.mkdir(exist_ok=True)
    (DADOS / nome).write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")


def http_json(url, metodo="GET", corpo=None, cabecalhos=None, tentativas=3):
    dados = json.dumps(corpo).encode() if corpo is not None else None
    cab = {"User-Agent": "painel-honda/1.0", **(cabecalhos or {})}
    if dados:
        cab["Content-Type"] = "application/json"
    ultimo = None
    for _ in range(tentativas):
        try:
            req = urllib.request.Request(url, data=dados, headers=cab, method=metodo)
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            texto = e.read().decode(errors="replace")[:500]
            ultimo = f"HTTP {e.code}: {texto}"
            if e.code < 500 and e.code != 429:
                break
        except Exception as e:  # rede instável
            ultimo = str(e)
    raise RuntimeError(ultimo)


# ---------------------------------------------------------------- Instagram

def chave_post(p):
    """O código do link é o mesmo na Meta e no Apify, então trocar de fonte não duplica posts."""
    achado = re.search(r"/(?:p|reel|reels|tv)/([^/?#]+)", p.get("link") or "")
    return achado.group(1) if achado else p["id"]


def registrar_perfil(reg, novos, agora, nome, seguidores, total):
    """Junta os posts novos ao histórico do perfil. Os horários ficam sempre em UTC, no formato da Meta."""
    juntos = {chave_post(p): p for p in reg.get("posts", [])}
    juntos.update({chave_post(p): p for p in novos})
    limite = (agora - timedelta(days=DIAS_GUARDADOS)).strftime("%Y-%m-%dT%H:%M:%S+0000")
    hoje = agora.astimezone(FUSO).date().isoformat()
    hist = [s for s in reg.get("seguidores_hist", []) if s["data"] != hoje]
    return {
        "nome": nome, "seguidores": seguidores, "total_posts": total,
        "seguidores_hist": (hist + [{"data": hoje, "seguidores": seguidores}])[-120:],
        "posts": sorted((p for p in juntos.values() if p["ts"] >= limite), key=lambda p: p["ts"], reverse=True),
        "coletado_em": agora.isoformat(),
    }


def post_da_meta(m):
    """Curtidas e comentários são os do momento da coleta. Sem 'curtidas', o perfil esconde esse número."""
    post = {"id": m["id"], "ts": m["timestamp"], "tipo": m.get("media_product_type") or m.get("media_type"),
            "link": m.get("permalink", "")}
    if m.get("like_count") is not None:
        post["curtidas"] = m["like_count"]
    if m.get("comments_count") is not None:
        post["comentarios"] = m["comments_count"]
    legenda = " ".join((m.get("caption") or "").split())
    if legenda:
        post["legenda"] = legenda if len(legenda) <= 110 else legenda[:109].rstrip() + "…"
    return post


def post_do_apify(p):
    ts = datetime.fromisoformat(p["timestamp"].replace("Z", "+00:00")).astimezone(timezone.utc)
    codigo = p.get("shortCode") or p["id"]
    return {"id": str(p.get("id") or codigo), "ts": ts.strftime("%Y-%m-%dT%H:%M:%S+0000"),
            "tipo": "REELS" if p.get("productType") == "clips" or p.get("type") == "Video" else "FEED",
            "link": p.get("url") or f"https://www.instagram.com/p/{codigo}/"}


def coletar_instagram_apify(agora, base):
    """Lê os perfis públicos pelo Apify, sem login. Por dia: 1 resultado por perfil (seguidores e 12 últimos posts).
    Só na primeira vez de cada perfil busca também os posts dos últimos 31 dias."""
    unidades = {u["instagram"].lower(): u for u in CONFIG["unidades"] if u.get("instagram")}
    try:
        perfis = apify_executar({"usernames": list(unidades)}, ATOR_IG_PERFIL)
    except Exception as e:
        msg = str(e).replace(APIFY_TOKEN, "***")[:300]
        print(f"[erro] Instagram (Apify): {msg}", file=sys.stderr)
        for u in unidades.values():
            base.setdefault(u["instagram"], {"posts": []})["erro"] = msg
        return base, False
    lidos = {(p.get("username") or "").lower(): p for p in perfis if p.get("followersCount") is not None}

    faltam = [n for n in unidades if n in lidos and not base.get(unidades[n]["instagram"], {}).get("mes_lido")]
    antigos, mes_ok = {}, False
    if faltam:
        try:
            itens = apify_executar({"username": faltam, "resultsLimit": 45, "skipPinnedPosts": False,
                                    "onlyPostsNewerThan": "31 days"}, ATOR_IG_POSTS)
            mes_ok = True
            for p in itens:
                achado = re.search(r"instagram\.com/([^/?#]+)", p.get("inputUrl") or "")
                dono = (achado.group(1) if achado else p.get("ownerUsername") or "").lower()
                if dono in unidades and p.get("timestamp"):
                    antigos.setdefault(dono, []).append(post_do_apify(p))
        except Exception as e:
            print(f"[aviso] Posts do mês (Apify): {str(e).replace(APIFY_TOKEN, '***')[:300]}", file=sys.stderr)

    ok = False
    for nome, u in unidades.items():
        user, reg = u["instagram"], base.get(u["instagram"], {"posts": []})
        d = lidos.get(nome)
        if not d:
            reg["erro"] = "perfil não veio na coleta de hoje"
            print(f"[erro] @{user}: {reg['erro']}", file=sys.stderr)
            base[user] = reg
            continue
        novos = antigos.get(nome, []) + [post_do_apify(p) for p in d.get("latestPosts") or [] if p.get("timestamp")]
        base[user] = registrar_perfil(reg, novos, agora, d.get("fullName") or u["nome"],
                                      d.get("followersCount"), d.get("postsCount"))
        base[user]["mes_lido"] = bool(reg.get("mes_lido") or mes_ok)
        ok = True
        print(f"[ok] @{user}: {len(base[user]['posts'])} posts no histórico")
    return base, ok


def descobrir_conta_ig():
    """Sem IG_USER_ID, usa a primeira conta de Instagram ligada a uma Página que o token enxerga."""
    global IG_USER_ID
    try:
        r = http_json(f"{GRAPH}/me/accounts?" + urllib.parse.urlencode(
            {"fields": "name,instagram_business_account", "limit": 100, "access_token": META_TOKEN}))
        IG_USER_ID = next((p["instagram_business_account"]["id"] for p in r.get("data", [])
                           if p.get("instagram_business_account")), "")
    except Exception as e:
        print(f"[erro] Conta de consulta da Meta: {str(e).replace(META_TOKEN, '***')[:300]}", file=sys.stderr)


def coletar_instagram(agora):
    base = ler_json("instagram.json", {})
    if META_TOKEN and not IG_USER_ID:
        descobrir_conta_ig()
    if not (META_TOKEN and IG_USER_ID):
        if APIFY_TOKEN and not META_TOKEN:
            return coletar_instagram_apify(agora, base)
        print("[aviso] Sem META_TOKEN ou sem conta de consulta: Instagram não coletado", file=sys.stderr)
        if META_TOKEN:
            diagnosticar_meta()
        return base, False

    ok = False
    for u in CONFIG["unidades"]:
        user = u.get("instagram")
        if not user:
            continue
        reg = base.get(user, {"posts": []})
        campos = (
            f"business_discovery.username({user})"
            "{username,name,profile_picture_url,followers_count,media_count,"
            "media.limit(60){id,timestamp,media_type,media_product_type,permalink,like_count,comments_count,caption}}"
        )
        url = f"{GRAPH}/{IG_USER_ID}?" + urllib.parse.urlencode(
            {"fields": campos, "access_token": META_TOKEN})
        try:
            bd = http_json(url)["business_discovery"]
        except Exception as e:
            reg["erro"] = str(e)[:300]
            print(f"[erro] @{user}: {reg['erro']}", file=sys.stderr)
            base[user] = reg
            continue

        novos = [post_da_meta(m) for m in bd.get("media", {}).get("data", [])]
        base[user] = registrar_perfil(reg, novos, agora, bd.get("name") or u["nome"],
                                      bd.get("followers_count"), bd.get("media_count"))
        posts = base[user]["posts"]
        ok = True
        print(f"[ok] @{user}: {len(posts)} posts no histórico")
    if not ok:
        diagnosticar_meta()
    return base, ok


def melhores_da_semana(base, agora):
    """Os 5 posts com mais curtidas e comentários em 7 dias, no geral e por estado (os mesmos que a página mostra)."""
    hoje = agora.astimezone(FUSO).date()
    posts = {}
    for u in CONFIG["unidades"]:
        for p in base.get(u.get("instagram"), {}).get("posts", []):
            d = datetime.strptime(p["ts"], "%Y-%m-%dT%H:%M:%S%z").astimezone(FUSO).date()
            if 1 <= (hoje - d).days <= DIAS_DESTAQUE and ("curtidas" in p or "comentarios" in p):
                item = posts.setdefault(chave_post(p), {"user": u["instagram"], "ufs": set(), "posts": [],
                                        "nota": (p.get("curtidas", 0) + p.get("comentarios", 0), p["ts"])})
                item["ufs"].add(u["uf"])
                item["posts"].append(p)
    ordem = sorted(posts, key=lambda k: posts[k]["nota"], reverse=True)
    escolhidos = set(ordem[:5])
    for uf in {u["uf"] for u in CONFIG["unidades"]}:
        escolhidos.update([k for k in ordem if uf in posts[k]["ufs"]][:5])
    return {k: posts[k] for k in ordem if k in escolhidos}


def salvar_capa(url, destino):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "painel-honda/1.0"}), timeout=40) as resp:
        bruto = resp.read(15_000_000)
    from PIL import Image  # instalado pela ação do GitHub
    import io
    img = Image.open(io.BytesIO(bruto)).convert("RGB")
    img.thumbnail((480, 860))
    img.save(destino, "JPEG", quality=78, progressive=True)


def coletar_capas(base, agora):
    """Guarda a imagem de capa dos melhores posts. Se falhar, a página mostra o cartão sem imagem."""
    pasta = DADOS / "capas"
    pasta.mkdir(parents=True, exist_ok=True)
    tops = melhores_da_semana(base, agora)
    por_perfil = {}
    for k, t in tops.items():
        if not (pasta / f"{k}.jpg").exists():
            por_perfil.setdefault(t["user"], []).append(k)
    for user, chaves in por_perfil.items():
        midias = []
        for campos in ("thumbnail_url,media_url", "media_url"):
            try:
                consulta = f"business_discovery.username({user}){{media.limit(30){{id,media_type,permalink,{campos}}}}}"
                midias = http_json(f"{GRAPH}/{IG_USER_ID}?" + urllib.parse.urlencode(
                    {"fields": consulta, "access_token": META_TOKEN}))["business_discovery"]["media"]["data"]
                break
            except Exception as e:
                print(f"[aviso] capas de @{user} ({campos}): {str(e).replace(META_TOKEN, '***')[:200]}", file=sys.stderr)
        for m in midias:
            k = chave_post({"id": m["id"], "link": m.get("permalink")})
            if k not in chaves:
                continue
            url = m.get("thumbnail_url") or (m.get("media_url") if m.get("media_type") != "VIDEO" else None)
            if not url:
                print(f"[aviso] capa de {k}: a Meta não enviou imagem ({m.get('media_type')})")
                continue
            try:
                salvar_capa(url, pasta / f"{k}.jpg")
                print(f"[ok] capa de {k}")
            except Exception as e:
                print(f"[aviso] capa de {k}: {type(e).__name__}", file=sys.stderr)
    for k, t in tops.items():
        if (pasta / f"{k}.jpg").exists():
            for p in t["posts"]:
                p["capa"] = f"capas/{k}.jpg"
    for arq in pasta.glob("*.jpg"):  # só as capas em uso ficam no repositório
        if arq.stem not in tops:
            arq.unlink()


def diagnosticar_meta():
    """Mostra no log o que o token enxerga (sem expor o token)."""
    print("---- diagnóstico Meta ----")
    testes = {
        "quem é o token": f"{GRAPH}/me?fields=id,name",
        "permissões concedidas": f"{GRAPH}/me/permissions",
        "Páginas visíveis": f"{GRAPH}/me/accounts?fields=name,instagram_business_account&limit=50",
        "conta IG_USER_ID": f"{GRAPH}/{IG_USER_ID}?fields=id,username",
    }
    for nome, url in testes.items():
        sep = "&" if "?" in url else "?"
        try:
            r = http_json(url + sep + "access_token=" + urllib.parse.quote(META_TOKEN), tentativas=1)
            if nome == "permissões concedidas":
                r = [f"{p['permission']}={p['status']}" for p in r.get("data", [])]
            print(f"[diag] {nome}: {json.dumps(r, ensure_ascii=False)[:600]}")
        except Exception as e:
            print(f"[diag] {nome}: ERRO {str(e)[:300]}")
    print("---- fim do diagnóstico ----")


# ---------------------------------------------------------------- Google

PLACES = "https://places.googleapis.com/v1"
CAMPOS_DET = "id,displayName,formattedAddress,rating,userRatingCount,googleMapsUri"


def nome_do_link(link):
    """Segue o link share.google e tenta extrair o nome do negócio do destino."""
    url = link
    for _ in range(6):
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}, method="GET")

        class SemRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None

        abridor = urllib.request.build_opener(SemRedirect)
        try:
            r = abridor.open(req, timeout=20)
            break
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urllib.parse.urljoin(url, e.headers["Location"])
                continue
            break
        except Exception:
            break
    p = urllib.parse.urlparse(url)
    if "/maps/place/" in p.path:
        return urllib.parse.unquote_plus(p.path.split("/maps/place/")[1].split("/")[0])
    q = urllib.parse.parse_qs(p.query).get("q")
    return q[0] if q else None


def resolver_place_id(u, cache):
    if u.get("google_place_id"):
        return u["google_place_id"]
    if u["id"] in cache:
        return cache[u["id"]]["place_id"]
    consulta = None
    if u.get("google_link"):
        try:
            consulta = nome_do_link(u["google_link"])
        except Exception:
            consulta = None
    consulta = consulta or u["google_busca"]
    r = http_json(
        f"{PLACES}/places:searchText", "POST",
        {"textQuery": consulta, "languageCode": "pt-BR", "regionCode": "BR"},
        {"X-Goog-Api-Key": GOOGLE_KEY,
         "X-Goog-FieldMask": "places.id,places.displayName,places.formattedAddress"},
    )
    lugares = r.get("places", [])
    if not lugares:
        raise RuntimeError(f"nenhum resultado para '{consulta}'")
    pid = lugares[0]["id"]
    cache[u["id"]] = {"place_id": pid, "consulta": consulta,
                      "nome": lugares[0].get("displayName", {}).get("text", "")}
    return pid




def apify_executar(entrada, ator=APIFY_ATOR):
    """Inicia uma execução do Apify, espera terminar (sem iniciar outra em paralelo) e devolve os itens."""
    tok = urllib.parse.urlencode({"token": APIFY_TOKEN})
    run = http_json(f"https://api.apify.com/v2/acts/{ator}/runs?{tok}&timeout=900" + ("&memory=2048" if ator == APIFY_ATOR else ""),
                    "POST", entrada, tentativas=1)["data"]
    rid, ds = run["id"], run["defaultDatasetId"]
    print(f"   Apify: execução iniciada ({ator})")
    import time
    status = run.get("status")
    for _ in range(100):  # até ~16 min
        if status in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            break
        time.sleep(10)
        status = http_json(f"https://api.apify.com/v2/actor-runs/{rid}?{tok}")["data"]["status"]
    print(f"   Apify: execução terminou com status {status}")
    if status not in ("SUCCEEDED", "TIMED-OUT", "ABORTED"):
        raise RuntimeError(f"execução do Apify terminou com status {status}")
    return http_json(f"https://api.apify.com/v2/datasets/{ds}/items?{tok}&clean=true")


def coletar_google_apify(agora, base, cache):
    """Nota, total e datas das avaliações recentes via Apify, numa única execução para todos os perfis."""
    hoje = agora.astimezone(FUSO).date().isoformat()
    unidades = CONFIG["unidades"]
    # O Apify cobra por avaliação lida: na 1ª vez lê 31 dias; depois, só desde a última coleta (com 2 dias de folga).
    ultimas = []
    for u in unidades:
        reg = base.get(u["id"], {})
        hist = reg.get("historico", [])
        ultimas.append(hist[-1]["data"] if hist and "avaliacoes" in reg else "")
    desde = (agora - timedelta(days=31)).date().isoformat()
    if ultimas and all(ultimas):
        desde = max(desde, (datetime.fromisoformat(min(ultimas)) - timedelta(days=2)).date().isoformat())
    pid_de = {u["id"]: (u.get("google_place_id") or cache.get(u["id"], {}).get("place_id") or "") for u in unidades}
    entrada = {"language": "pt-BR", "maxReviews": 150, "reviewsSort": "newest",
               "reviewsStartDate": desde, "maxImages": 0, "scrapeContacts": False,
               "skipClosedPlaces": False, "maxCrawledPlacesPerSearch": 1}
    com_id = [u for u in unidades if pid_de[u["id"]]]
    sem_id = [u for u in unidades if not pid_de[u["id"]]]
    if com_id:
        entrada["startUrls"] = [{"url": f"https://www.google.com/maps/search/?api=1&query=Google&query_place_id={pid_de[u['id']]}"}
                                for u in com_id]
    if sem_id:
        entrada["searchStringsArray"] = [u["google_busca"] for u in sem_id]
    try:
        itens = apify_executar(entrada)
    except Exception as e:
        msg = str(e).replace(APIFY_TOKEN, "***")[:300]
        print(f"[erro] Google (Apify): {msg}", file=sys.stderr)
        for u in unidades:
            reg = base.get(u["id"], {"historico": []}); reg["erro"] = msg; base[u["id"]] = reg
        return base, cache, False

    por_pid = {i.get("placeId"): i for i in itens if i.get("placeId")}
    por_busca = {i.get("searchString"): i for i in itens if i.get("searchString")}
    ok = False
    for u in unidades:
        reg = base.get(u["id"], {"historico": []})
        d = por_pid.get(pid_de[u["id"]]) if pid_de[u["id"]] else por_busca.get(u["google_busca"])
        if not d:
            reg["erro"] = "perfil não veio na coleta de hoje"
            print(f"[erro] Google {u['id']}: {reg['erro']}", file=sys.stderr)
            base[u["id"]] = reg
            continue
        novo_pid = d.get("placeId") or pid_de[u["id"]]
        if novo_pid and u["id"] not in cache:
            cache[u["id"]] = {"place_id": novo_pid, "consulta": u["google_busca"], "nome": d.get("title", "")}
        hist = [h for h in reg.get("historico", []) if h["data"] != hoje]
        hist.append({"data": hoje, "nota": d.get("totalScore"), "total": d.get("reviewsCount") or 0})
        recentes = {r["id"]: r for r in reg.get("avaliacoes", [])}
        for r in d.get("reviews") or []:
            ts = r.get("publishedAtDate")
            if not ts:
                continue
            rid = r.get("reviewId") or f"{ts}-{r.get('name', '')}"
            recentes[rid] = {"id": rid, "ts": ts, "estrelas": r.get("stars")}
        corte = (agora - timedelta(days=DIAS_GUARDADOS)).isoformat()[:10]
        avals = sorted((r for r in recentes.values() if r["ts"] >= corte), key=lambda r: r["ts"], reverse=True)
        base[u["id"]] = {
            "avaliacoes": avals,
            "place_id": novo_pid,
            "nome_google": d.get("title", ""),
            "endereco": d.get("address", ""),
            "link_maps": d.get("url", ""),
            "historico": hist[-DIAS_GUARDADOS:],
        }
        ok = True
        print(f"[ok] Google {u['id']}: {d.get('title')} · nota {d.get('totalScore')} · "
              f"{d.get('reviewsCount')} avaliações · {len(d.get('reviews') or [])} recentes lidas")
    return base, cache, ok


def google_em_dia(base, agora):
    """Todas as lojas já foram lidas hoje, sem erro?"""
    hoje = agora.astimezone(FUSO).date().isoformat()
    regs = [base.get(u["id"], {}) for u in CONFIG["unidades"]]
    return all(r.get("historico") and r["historico"][-1]["data"] == hoje and not r.get("erro") for r in regs)


def coletar_google(agora):
    base = ler_json("google.json", {})
    cache = ler_json("places.json", {})
    if os.environ.get("GITHUB_EVENT_NAME") == "push" and google_em_dia(base, agora):
        print("[ok] Google já lido hoje: usando os mesmos dados, sem gastar Apify")
        return base, cache, True
    if not GOOGLE_KEY and APIFY_TOKEN:
        return coletar_google_apify(agora, base, cache)
    if not GOOGLE_KEY:
        print("[aviso] Sem GOOGLE_PLACES_KEY nem APIFY_TOKEN: Google não coletado", file=sys.stderr)
        return base, cache, False
    hoje = agora.astimezone(FUSO).date().isoformat()
    ok = False
    for u in CONFIG["unidades"]:
        reg = base.get(u["id"], {"historico": []})
        try:
            pid = resolver_place_id(u, cache)
            d = http_json(f"{PLACES}/places/{pid}?languageCode=pt-BR",
                          cabecalhos={"X-Goog-Api-Key": GOOGLE_KEY, "X-Goog-FieldMask": CAMPOS_DET})
        except Exception as e:
            reg["erro"] = str(e)[:300]
            print(f"[erro] Google {u['id']}: {reg['erro']}", file=sys.stderr)
            base[u["id"]] = reg
            continue
        hist = [h for h in reg.get("historico", []) if h["data"] != hoje]
        hist.append({"data": hoje, "nota": d.get("rating"), "total": d.get("userRatingCount", 0)})
        base[u["id"]] = {
            "place_id": pid,
            "nome_google": d.get("displayName", {}).get("text", ""),
            "endereco": d.get("formattedAddress", ""),
            "link_maps": d.get("googleMapsUri", ""),
            "historico": hist[-DIAS_GUARDADOS:],
        }
        ok = True
        print(f"[ok] Google {u['id']}: nota {d.get('rating')} · {d.get('userRatingCount')} avaliações")
    return base, cache, ok


def main():
    agora = datetime.now(timezone.utc)
    if ler_json("meta.json", {}).get("amostra"):  # nunca misturar exemplo com dado real
        for nome in ("instagram.json", "google.json", "meta.json"):
            (DADOS / nome).unlink(missing_ok=True)
    ig, ok_ig = coletar_instagram(agora)
    if ok_ig and META_TOKEN and IG_USER_ID:
        try:
            coletar_capas(ig, agora)
        except Exception as e:  # capa é enfeite: nunca derruba a coleta
            print(f"[aviso] capas: {type(e).__name__}", file=sys.stderr)
    gg, cache, ok_gg = coletar_google(agora)
    gravar_json("instagram.json", ig)
    gravar_json("google.json", gg)
    gravar_json("places.json", cache)
    meta = ler_json("meta.json", {})
    meta.update({
        "atualizado_em": agora.isoformat(),
        "fuso": CONFIG.get("fuso"),
        "amostra": False,
        "instagram_ok": ok_ig,
        "google_ok": ok_gg,
        "meta_posts_semana": CONFIG.get("meta_posts_semana"),
        "unidades": [{k: u.get(k, "") for k in ("id", "nome", "cidade", "uf", "marca", "instagram")}
                     for u in CONFIG["unidades"]],
    })
    gravar_json("meta.json", meta)
    if not (ok_ig or ok_gg):
        sys.exit("Nada foi coletado. Confira os Secrets do repositório.")


if __name__ == "__main__":
    main()
