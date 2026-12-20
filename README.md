# Lumo

Rede social de fotos feita do zero, com identidade visual e código próprios. O servidor usa apenas a biblioteca padrão do Python (SQLite incluso) e o frontend é JavaScript puro, sem build.

![CI](../../actions/workflows/ci.yml/badge.svg)

## Recursos

- Cadastro, login e logout (senha com PBKDF2, sessão por cookie HttpOnly)
- Feed com as publicações de quem você segue
- Curtir (toque duplo na foto também funciona), comentar e excluir os próprios posts
- Stories de 24 horas com visualizador
- Publicar foto com legenda (a imagem é reduzida no navegador antes do envio)
- Perfil com grade de fotos, contadores, seguir e edição de nome, bio e avatar
- Aba Explorar com sugestões de quem seguir
- Tema claro/escuro automático, layout pensado para celular

## Começando

Requisitos: Python 3.10+.

```bash
git clone <url-do-seu-repositorio>
cd lumo
python3 server.py
```

Abra http://localhost:8000.

Para popular o banco com usuários e fotos de demonstração, instale o Pillow (opcional) antes da primeira execução:

```bash
pip install -r requirements.txt
```

Usuário de demonstração: **ana** / **lumo123** (também: caio, lia, theo, marina, rafa).

### Opções

| Variável / flag | Padrão | Descrição |
|---|---|---|
| `PORT` | `8000` | Porta do servidor |
| `LUMO_DB` | `./lumo.db` | Caminho do banco SQLite |
| `LUMO_UPLOADS` | `./uploads` | Pasta das imagens enviadas |
| `--no-seed` | | Inicia com o banco vazio |

## Testes

```bash
python3 -m unittest discover -s tests -v
```

O GitHub Actions roda os testes e a checagem de sintaxe do JavaScript em cada push e pull request.

## Estrutura

```
server.py          API REST + arquivos estáticos (http.server + SQLite)
seed.py            dados de demonstração (usa Pillow)
static/            index.html, style.css, app.js
tests/             testes da API
uploads/           imagens enviadas (ignorada pelo git)
.github/workflows/ CI
```

## API

| Método | Rota | Função |
|---|---|---|
| POST | `/api/register`, `/api/login`, `/api/logout` | Autenticação |
| GET / PUT | `/api/me` | Usuário atual / editar perfil |
| GET | `/api/feed`, `/api/explore` | Feed e explorar |
| POST | `/api/posts` | Nova publicação (`image` em data URL, `caption`) |
| DELETE | `/api/posts/:id` | Excluir post próprio |
| POST | `/api/posts/:id/like` | Curtir / descurtir |
| GET / POST | `/api/posts/:id/comments` | Listar / comentar |
| GET | `/api/users/:username` | Perfil e fotos |
| POST | `/api/users/:username/follow` | Seguir / deixar de seguir |
| GET / POST | `/api/stories` | Stories ativos / novo story |

## Produção

Este projeto é um ponto de partida. Antes de publicar na internet: coloque-o atrás de um proxy com HTTPS e adicione `Secure` ao cookie de sessão, limite o tamanho e a taxa de requisições, e considere migrar para Postgres e armazenamento de objetos para as imagens.

## Licença

MIT. Veja [LICENSE](LICENSE).
