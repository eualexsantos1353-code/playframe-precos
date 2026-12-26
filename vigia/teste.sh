#!/data/data/com.termux/files/usr/bin/bash
# Teste do vigia: le o preco de 4 jogos na pagina publica da PS Store Brasil.
# So le e mostra na tela. Nao instala, nao guarda e nao muda nada.
set -u
LOJA="${LOJA:-https://store.playstation.com/pt-br}"
PASTA=$(mktemp -d); trap 'rm -rf "$PASTA"' EXIT
for p in curl jq; do command -v "$p" >/dev/null || { echo "Falta o programa $p. Manda print pro Claude."; exit 1; }; done

limpa() { sed -E 's/<!--[^>]*-->//g; s/<[^>]*>/ /g; s/&nbsp;|&#160;|\xc2\xa0/ /g; s/ +/ /g; s/^ //; s/ $//'; }
campo() { # campo <arquivo> <nome do campo>: um valor por linha, na ordem das ofertas
  grep -oE "data-qa=\"mfeCtaMain#offer[0-9]+#$2\"[^>]*>[^<]*" "$1" | sed -E 's/^[^>]*>//' | limpa | awk 'NF && !v[$0]++'
}
ficha() { # dados que a propria loja publica pra buscadores
  sed -E 's/<script/\n<script/g; s#</script>#\n#g' "$1" | grep -E '^<script[^>]*ld\+json' | sed -E 's/^<script[^>]*>//' |
    jq -r 'select(.offers) | (.offers|if type=="array" then .[0] else . end) as $o | "\(.name // "")\t\($o.price // "")\t\($o.priceCurrency // "")"' 2>/dev/null | head -1
}

ok=0; total=0
le() { # le <nome> <codigo>
  total=$((total+1)); local f="$PASTA/p.html" c t nome="" preco="" moeda=""
  c=$(curl -sSL --compressed -m 40 -A "Mozilla/5.0 (compatible; Playframe)" -H "Accept-Language: pt-BR" -o "$PASTA/bruto" -w '%{http_code}' "$LOJA/product/$2" 2>"$PASTA/erro") || c="sem resposta"
  echo; echo "$1"
  if [ "$c" != 200 ]; then echo "  FALHOU: a loja respondeu $c $(head -c 90 "$PASTA/erro")"; return; fi
  tr '\r\n' '  ' < "$PASTA/bruto" > "$f"; t=$(limpa < "$f")
  IFS=$'\t' read -r nome preco moeda <<< "$(ficha "$f")"
  local agora de fim menor
  agora=$(campo "$f" finalPrice | paste -sd'|' - ); de=$(campo "$f" originalPrice | head -1)
  fim=$(grep -oE 'A oferta termina em [0-9/]+' <<< "$t" | head -1); menor=$(grep -oE 'Menor preço nos últimos 30 dias: ?R\$ ?[0-9.,]*[0-9]' <<< "$t" | head -1)
  if grep -q 'R\$' <<< "$agora" || { [ "$moeda" = BRL ] && [ -n "$preco" ]; }; then ok=$((ok+1)); echo "  OK"; else echo "  FALHOU: abriu, mas sem preco ($(wc -c < "$f") letras, R\$ x$(grep -oE 'R\$' "$f" | wc -l))"; fi
  [ -n "$agora" ] && echo "  na tela: $agora"
  [ -n "$de" ] && echo "  antes: $de"
  [ -n "$preco" ] && echo "  na ficha: $preco $moeda"
  [ -n "$fim" ] && echo "  $fim"
  [ -n "$menor" ] && echo "  $menor"
  return 0
}

echo "TESTE DE PRECO - PS STORE BRASIL - $(date '+%d/%m %H:%M')"
le "Red Dead Redemption 2" UP1004-CUSA03041_00-REDEMPTIONFULL02; sleep 2
le "God of War"            UP9000-CUSA07408_00-00000000GODOFWAR; sleep 2
le "The Witcher 3"         UP4497-PPSA10407_00-00000000000000N2; sleep 2
le "The Crew 2"            UP0001-CUSA09311_00-GAME000000000000
echo; echo "RESULTADO: $ok de $total com preco. Manda print pro Claude."
