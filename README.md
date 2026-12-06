# Planetário de heluiz

Meus repositórios públicos no GitHub como um sistema solar em 3D: **https://heluiz.github.io**

Cada planeta é um repositório. A distância até o sol mostra o último push, o volume mostra o código, as faixas são as linguagens, os anéis são releases e as luas são pull requests. O fork aparece como cometa.

## Como funciona

- `index.html`: a página inteira, com o 3D feito à mão em WebGL, sem bibliotecas.
- `dados.json`: os dados públicos da conta. A página lê este arquivo ao abrir.
- `planetario.svg`: a prévia animada que aparece no meu perfil.
- `scripts/atualizar.py`: busca os dados na API do GitHub e gera os dois arquivos acima. Só entram repositórios públicos.
- `.github/workflows/atualizar.yml`: roda o script todo dia às 6h41 (horário de Brasília) e salva o que mudou. Também dá para rodar à mão na aba Actions.
