# Playframe — servidor verificador de preços

Confere sozinho o preço da **licença primária no Pix** dos jogos PS4 nas
6 lojas (NGCP Games, Fonte dos Games, DW Games, Rafa Gamer,
Hometeky Games e Nexus Games), guarda
histórico em SQLite e gera alertas de queda de preço, flash sale
(queda ≥ 15%), cupom novo e preço-alvo atingido.

Só Python 3.12 da biblioteca padrão — sem `pip install`, roda no Termux
e em qualquer nuvem.

## Como rodar

No Termux (ou qualquer lugar), a partir da pasta do projeto:

```sh
python3 server/app.py
```

Isso sobe a API na porta **8788** e já começa a conferir os preços,
repetindo a cada **2 horas**. Na primeira vez, o banco
`server/playframe.db` é criado a partir do `seed_catalog.json`
(preços já conferidos, com a data deles).

Conferência única, sem subir o servidor:

```sh
python3 -m server.check              # catálogo todo
python3 server/check.py --store dw   # só uma loja
python3 -m server.check --game gta-v
```

Configuração por variável de ambiente: `PLAYFRAME_PORT` (8788),
`PLAYFRAME_INTERVAL_HOURS` (2), `PLAYFRAME_DELAY` (1.5s entre
requisições, para ser respeitoso com as lojas), `PLAYFRAME_DB`,
`PLAYFRAME_NO_SCHEDULER=1` (só API, sem conferir sozinho).

## API (JSON, CORS liberado)

| Rota | O que devolve |
|---|---|
| `GET /api/health` | status do servidor |
| `GET /api/catalog` | catálogo no schema do seed, preço mais recente + `status` + `checked_at` por oferta |
| `GET /api/alerts` | alertas (`price_drop`, `flash_sale`, `coupon`, `target_hit`) |
| `GET /api/history?game_id=gta-v` | histórico de conferências do jogo |
| `GET /api/coupons` | cupons conhecidos |
| `GET /api/targets` | preços-alvo cadastrados |
| `POST /api/targets` | cadastra alvo: `{"game_id":"gta-v","target_pix":30}` |
| `POST /api/check` | confere agora (opcional: `{"stores":["dw"]}`) |

**Sem autenticação na v1** — pensado para rede local/Termux. Não exponha
direto na internet sem um proxy com autenticação na frente.

## Regras de honestidade

- Preço nunca é inventado: o Pix só é calculado do preço-base quando o
  desconto do Pix é confirmado na própria página da loja naquela rodada
  (NGCP/Rafa/Fonte: 5% OFF; DW: preço Pix explícito por SKU). Sem
  confirmação → oferta fica `status: "error"`.
- Oferta que falha mantém o último preço bom **e a data dele**, com
  `error` e `last_attempt_at` explicando a última tentativa.
- Cupons: os do seed + detecção de "cupom XXXX" na home das lojas +
  cadastro manual em `server/coupons.json` (lista no mesmo formato dos
  cupons do seed).

## Testes

```sh
python3 -m unittest discover -s server/tests -v   # parsers + alertas (offline)
python3 server/tests/live_check.py                # ao vivo: 2 jogos por loja
```
