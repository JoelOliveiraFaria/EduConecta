# Workflows do GitHub Actions

O GitHub só procura workflows nesta pasta, na raiz do repositório.

Previstos (passo 7 do plano):

- **CI**: em cada push e pull request, `pytest` do Auth e do Gateway, `helm lint`
  e `helm template` do chart `EduConecta_projeto/charts/educonecta`.
- **CD**: em cada tag `v*`, build e push para o Docker Hub das imagens
  `educonecta-auth`, `educonecta-gateway` e `educonecta-orchestrator`,
  com a tag Git e o SHA curto. Usa os secrets `DOCKERHUB_USERNAME` e `DOCKERHUB_TOKEN`.
