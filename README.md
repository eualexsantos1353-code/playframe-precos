# Playframe — verificador e preços públicos

Verificador de preços do aplicativo pessoal Playframe, rodando no
GitHub Actions a cada 2 horas, e os preços públicos que ele confere:
jogos de PS4, licença primária, no Pix, nas lojas NGCP Games, Fonte
dos Games, DW Games e Rafa Gamer.

Este repositório é público de propósito: minutos de Actions em repo
público não contam no limite mensal da conta. Aqui só há o código do
verificador (`server/` e `cloud/`) e dados públicos das lojas
(preços, cupons anunciados e histórico de conferências em
`state/playframe.db`). Nenhum dado pessoal, nenhuma conta e nenhum
código do aplicativo ficam neste repositório.

Arquivos que o app baixa: `catalog.json` (catálogo e ofertas),
`alerts.json` (quedas de preço e promoções), `lowest.json` (menor
preço já visto), `history.json` (histórico por jogo) e `status.json`
(última conferência). Quando uma loja não responde à conferência, a
oferta fica marcada como não conferida com a data do último preço
bom — preço nunca é inventado.
