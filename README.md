# Agenda Cultural — indexador

Primeiro marco do projeto: transformar divulgações soltas em registros pesquisáveis de eventos. O projeto recebe uma URL, texto colado ou imagem e salva os dados em um banco SQLite local e gratuito. Não expõe API neste marco.

## O que é extraído

- título, data e horário (quando disponíveis);
- local, endereço e cidade (quando identificáveis);
- URL original do evento e possível URL de ingressos;
- descrição curta e texto bruto para revisão;
- data de término, quando identificada;
- origem e data de indexação.

Links públicos são lidos por seus metadados Open Graph e JSON-LD, além do texto visível da página. Isso é especialmente útil para páginas institucionais e de plataformas de ingresso. Redes sociais podem impedir a leitura automatizada; nesses casos, use também o texto copiado da publicação ou uma imagem do card.

## Uso

Requer Python 3.11+ e não possui dependências obrigatórias.

```powershell
# pela URL
python -m event_indexer ingest --url "https://exemplo.org/evento"

# pelo texto encaminhado pelo grupo
python -m event_indexer ingest --text "Show de Ana. 12 de agosto, às 20h, no Teatro Municipal."

# não acionar a OpenAI neste comando
python -m event_indexer ingest --text "Divulgação em teste" --llm-off

# card/flyer (requer o executável tesseract no PATH)
python -m event_indexer ingest --image .\card.jpg

# visualizar os eventos já cadastrados
python -m event_indexer list
```

O arquivo padrão é `data/agenda-cultural.sqlite`. Para importar em outro local, use `--db caminho\agenda.sqlite` antes do subcomando.

Cada inclusão imprime o registro em JSON. Campos incertos permanecem vazios, em vez de serem inventados; o campo `raw_text` permite conferir e corrigir a origem depois.

## Enriquecimento opcional por OpenAI

O extrator usa regras locais primeiro. A OpenAI só é chamada quando **a data de início ou o local não foram identificados**. Assim, uma divulgação com ambos os campos completos não consome tokens, mesmo que a data de término esteja ausente.

Para habilitar, copie `.env.example` para `.env` e preencha a chave, ou defina as variáveis no ambiente antes de executar o comando. Variáveis do ambiente têm prioridade sobre `.env`. `OPENAI_DAILY_TOKEN_LIMIT` limita a soma de tokens de entrada e saída por dia (padrão: 50.000); o limite é verificado antes de cada chamada e o uso real retornado pela API é registrado no banco.

Cada evento guarda `llm_status`, modelo, id da requisição, tokens de entrada/saída/total e possível erro. Falhas de rede, credencial, cota ou resposta não válida não impedem o salvamento do evento; tentativas sem medição da API reservam uma estimativa da cota diária para evitar repetições ilimitadas.

Use `--llm-off` em `ingest` para desativar deliberadamente a LLM naquela execução. O evento será salvo com `llm_status: "disabled"`.

## API HTTP

A API usa o mesmo banco SQLite e o mesmo pipeline do CLI. Instale o projeto e execute em desenvolvimento:

```powershell
python -m pip install -e .
$env:AGENDA_ENV = "development"
uvicorn event_indexer.api:app --reload --host 127.0.0.1 --port 8000
```

Em desenvolvimento, a documentação interativa está disponível em `http://127.0.0.1:8000/docs` e CORS aceita origens locais. Use `AGENDA_DB` para trocar o caminho do banco. Em produção, configure `AGENDA_ENV=production` e `AGENDA_CORS_ORIGINS=https://seu-dominio.example`; sem origens configuradas, CORS fica bloqueado.

### Rotas

| Método | Rota | Finalidade |
| --- | --- | --- |
| `GET` | `/health` | Estado do serviço e ambiente ativo. |
| `GET` | `/events` | Lista os eventos indexados. |
| `GET` | `/events/{id}` | Consulta um evento. Retorna `404` se não existir. |
| `POST` | `/events` | Indexa uma divulgação por texto ou URL. |

```bash
# health check
curl http://127.0.0.1:8000/health

# indexar texto sem chamar LLM
curl -X POST http://127.0.0.1:8000/events \
  -H 'Content-Type: application/json' \
  -d '{"source_type":"text","source":"Show de Ana. 12 de agosto, às 20h. Local: Teatro Municipal.","llm_off":true}'

# indexar URL; a LLM só será usada se faltar data ou local
curl -X POST http://127.0.0.1:8000/events \
  -H 'Content-Type: application/json' \
  -d '{"source_type":"url","source":"https://exemplo.org/evento"}'

# consultar dados
curl http://127.0.0.1:8000/events
curl http://127.0.0.1:8000/events/1
```

### Produção no ZimaOS / Docker

O `Dockerfile` inicia Uvicorn com dois workers e `compose.yml` persiste o SQLite em `./data`. No servidor, copie `.env.example` para `.env`, preencha as credenciais e defina o domínio permitido:

```bash
export AGENDA_CORS_ORIGINS=https://agenda.seu-dominio.example
docker compose up -d --build
```

O serviço estará na porta `8000`; publique-o atrás do proxy reverso/TLS já configurado no servidor. Não exponha a porta diretamente à internet sem HTTPS.

## Próximos passos (fora deste marco)

1. tela de revisão/edição humana para dados incompletos;
2. conectores autorizados para as redes usadas pelo grupo;
3. API de leitura e calendário público consumindo este banco.
