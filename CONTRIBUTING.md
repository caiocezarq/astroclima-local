# Como Contribuir com o AstroClima Local

Contribuições, sugestões de novos alvos astronômicos (especialmente do Hemisfério Sul) e melhorias de interface são bem-vindas!

## Fluxo recomendado
1. Faça um fork ou crie uma branch a partir da `main`:
   ```bash
   git checkout -b feat/minha-melhoria
   ```
2. Nunca inclua arquivos sensíveis ou locais no commit (`.env`, `data/config.json`, `data/agenda.json`, `*.bsp`, `*.tle`).
3. Teste localmente antes de abrir o Pull Request:
   ```bash
   python -m compileall app
   ```
4. Abra um Pull Request descrevendo o que foi alterado e como validar.
