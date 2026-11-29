# PrecosPSN

Scraper de preços da PS Store que roda no GitHub Actions e grava `precos.json`.

## Passo a passo
1. Crie um repositório novo e envie estes arquivos.
2. Em **Settings → Actions → General → Workflow permissions**, marque *Read and write permissions*.
3. Preencha `jogos.txt`: um jogo por linha, pelo **nome** (o script acha sozinho) ou pela URL da PS Store. No app: Sua conta → Preços → *Copiar lista de jogos* e cole.
4. **Actions → Teste PS Store → Run workflow.** Olhe o log:
   - `HTTP 200` + preço → siga para o passo 5.
   - `403` ou `429` → o IP do GitHub está barrado; esta opção não serve.
   - `200` sem preço → a página mudou de formato; mande o log.
5. **Actions → Atualizar precos → Run workflow** (depois roda sozinho a cada 6 h).
6. O app baixa:
   `https://raw.githubusercontent.com/SEU_USUARIO/SEU_REPO/main/precos.json`
   (repositório público; em privado a URL raw exige token).

## Formato do precos.json
```json
{ "updated": "2026-11-29T12:00:00Z", "locale": "pt-br",
  "games": { "concept:10000000": {
      "name": "...", "url": "...", "status": "ok",
      "price": "R$ 199,90", "base": "R$ 299,90",
      "price_value": 199.9, "base_value": 299.9,
      "discount": "-33%", "ends": null, "currency": "BRL",
      "offers": [ ... até 6 edições ... ] } } }
```
`ids.json` guarda os nomes já resolvidos (o workflow também o salva).

Se um jogo falhar numa rodada, o último preço é mantido e `status` vira `falhou: ...`.

Região: variável `PS_LOCALE` (padrão `pt-br`; ex.: `en-us`).

## Aviso
Parser baseado no `__NEXT_DATA__` da página, sem teste contra a loja real (sem rede aqui).
