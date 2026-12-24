# Painel Semanal Honda

Mostra, toda segunda de manhã, quais lojas Honda Cometa Motocenter postaram no Instagram e como estão as avaliações no Google. Inspirado no Painel Diário Cometa (4 rodas), de João Paulo Lima; o coletor é uma adaptação do dele.

Os dados em `data/` são da última coleta. Enquanto não houver chave da Meta, só o Google é coletado.

## Colocar no ar
1. Em **Settings → Secrets and variables → Actions**, crie os segredos abaixo. Nunca coloque os valores em arquivo ou mensagem.

| Nome | O que é |
|---|---|
| `META_TOKEN` | token do usuário do sistema no Business Manager, com `instagram_basic`, `instagram_manage_insights`, `pages_read_engagement`, `pages_show_list`, `ads_read` e `business_management` |
| `IG_USER_ID` | opcional: ID da conta comercial de Instagram que faz a consulta. Sem ele, o programa descobre pelo token |
| `APIFY_TOKEN` | conta do Apify, que lê o Google Maps e, sem a chave da Meta, também o Instagram (cobra por uso) |

Dá para começar só com uma das fontes: a outra aparece como "sem coleta" até a chave ser cadastrada.

No lugar do Apify, dá para usar `GOOGLE_PLACES_KEY`. Nesse caso, as avaliações novas só aparecem depois de alguns dias de histórico.

2. Em **Actions → Atualização semanal → Run workflow**, faça a primeira coleta. Depois ela roda sozinha toda segunda de manhã, com reserva na terça.
3. Confira em `data/places.json` se o Google achou a loja certa de cada cidade. Se errou, preencha `google_place_id` no `config.json`.

## Publicar o site
O repositório nasce privado, e a coleta funciona assim mesmo. Para ter um link público:
1. No plano gratuito, o Pages só publica repositório público. Aí os dados coletados também ficam públicos.
2. Em **Settings → Pages → Source**, escolha **GitHub Actions**.
3. Em **Settings → Secrets and variables → Actions → Variables**, crie `PUBLICAR_SITE` com o valor `sim`.

## Mudar as lojas
Edite `config.json`. Para acompanhar só o Google de uma unidade, deixe `instagram` vazio.

## Meta de posts por semana
Em `config.json`, troque `meta_posts_semana` de `null` para um número, como `5`. O painel passa a mostrar quem bateu a meta. Com `null`, ela não aparece.

## O que gasta coleta
Mudar só o `index.html` atualiza o site sem coletar de novo. Mudar `config.json` ou `scripts/` refaz o Instagram, e o Google só se ainda não foi lido no dia.

## Ver com dados de exemplo
`python3 scripts/gerar_amostra.py` e depois `python3 -m http.server`.
