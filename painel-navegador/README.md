# Painel de navegador remoto — Shopee

Projeto isolado em branch própria; não altera a vitrine `index.html`.

## Arquitetura
- `server.py`: FastAPI + Playwright; Chromium persistente no servidor.
- `static/index.html`: interface web para celular, vídeo/screenshot e comandos básicos.
- Login Shopee é feito pelo próprio usuário dentro da tela transmitida; credenciais não passam pelo painel de chat.
- Sessão fica no volume privado `./data`; nunca versionar esse diretório.
- Acesso remoto exige autenticação forte, HTTPS e segredo de acesso. Não publicar porta aberta.

## Execução local / servidor
Consulte `requirements.txt`, `Dockerfile` e `docker-compose.yml`.

**Estado:** primeira versão de interface e backend em desenvolvimento. Ainda não implantado; depende de hospedagem persistente com Chromium e HTTPS.