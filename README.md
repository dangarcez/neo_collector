# neo-collectors

Automacao em Python para consultar Prometheus em intervalos configuraveis e materializar nodes e relacionamentos idempotentes no Neo4j a partir de um arquivo YAML.

## O que foi entregue

- CLI executavel localmente e em container.
- Leitura de configuracao via YAML com suporte a `${VAR}` e `${VAR:default}`.
- Polling continuo por job, com `--once` para execucao unica.
- Criacao/upsert de nodes com label base `Entity`, `node_uid` estavel, `origin`, `created_at` e `updated_at`.
- Criacao/upsert de relacionamentos com `rel_uid` estavel, `origin`, `created_at` e `updated_at`.
- Idempotencia por tipo + `name` para nodes e por origem + tipo + destino para relacionamentos.
- Escrita no Neo4j via driver oficial Python sobre Bolt.
- Testes unitarios para configuracao, engine e cliente Neo4j Bolt.
- Dockerfile, compose de demo e exemplos de configuracao.

## Arquitetura

O fluxo da aplicacao e:

1. Carregar e validar o YAML.
2. Executar cada query definida em `jobs`.
3. Resolver cada amostra retornada pelo Prometheus em nodes e relacionamentos.
4. Gerar Cypher idempotente.
5. Enviar o lote ao Neo4j usando o driver oficial Python sobre Bolt.

O campo de conexao do Neo4j agora e `neo4j.uri`, com esquemas suportados `bolt://`, `bolt+s://`, `bolt+ssc://`, `neo4j://`, `neo4j+s://` e `neo4j+ssc://`. Para ambiente local simples, o mais comum e `bolt://localhost:7687`.

## Estrutura

```text
neo_collectors/
  cli.py            # entrada de linha de comando
  config.py         # schema/validacao do YAML
  prometheus.py     # cliente de leitura no Prometheus
  engine.py         # resolve amostras em records de grafo
  cypher.py         # construcao de statements Cypher
  neo4j_bolt.py     # escrita no Neo4j via driver oficial/Bolt
  service.py        # scheduler de execucao
examples/
  config.sample.yml # exemplo generico
  config.demo.yml   # exemplo pronto para docker-compose
  prometheus.yml    # Prometheus de demo
tests/
  ...               # testes unitarios
```

## Formato do YAML

Os blocos principais sao:

- `prometheus`: endpoint, timeout, TLS e headers opcionais.
- `neo4j`: `uri` Bolt/Neo4j, database e credenciais.
- `runtime`: intervalo default, frequencia de loop e `dry_run`.
- `jobs`: lista de queries independentes.

Cada `job` aceita:

- `name`
- `query`
- `interval_seconds` opcional
- `nodes`
- `relationships`

Cada node aceita:

- `type`
- `template_hashes`
- `conditions` opcionais com comparacao `label == equals`
- `static_properties`
- `label_properties`

Cada relacionamento aceita:

- `type`
- `template_hashes`
- `source` e `target`
- `conditions` opcionais
- `static_properties` e `label_properties` opcionais

Cada endpoint de relacionamento aceita:

- `type`
- `match_static_attributes`
- `match_label_attributes`

Regras importantes:

- `name` e obrigatorio em todo node.
- `name` tambem e obrigatorio nos atributos de match de `source` e `target`.
- Labels, tipos de node, tipos de relacionamento e nomes de propriedades aceitam apenas `[A-Za-z_][A-Za-z0-9_]*`.
- Os campos `node_uid`, `rel_uid`, `origin`, `created_at`, `updated_at` e `template_hashes` reservados sao controlados pela aplicacao.

Campos especiais disponiveis para `label_properties` e `match_label_attributes`:

- `__value__`: valor numerico da amostra do Prometheus.
- `__timestamp__`: timestamp Unix da amostra.

Veja [examples/config.sample.yml](/home/garcez/neo_collectors/examples/config.sample.yml) e [examples/config.demo.yml](/home/garcez/neo_collectors/examples/config.demo.yml).

Exemplo de conexao Neo4j:

```yaml
neo4j:
  uri: bolt://localhost:7687
  database: neo4j
  username: neo4j
  password_env: NEO4J_PASSWORD
  verify_connectivity: true
```

## Execucao local

Instalacao:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

Rodar testes:

```bash
python3 -m unittest discover -s tests -v
```

Validar configuracao sem escrever no Neo4j:

```bash
export NEO4J_PASSWORD=secret
neo-collectors --config examples/config.sample.yml --once --dry-run --log-level DEBUG
```

Executar continuamente:

```bash
export NEO4J_PASSWORD=secret
neo-collectors --config examples/config.sample.yml
```

Executar apenas um job:

```bash
neo-collectors --config examples/config.sample.yml --job kubernetes_pods --once
```

## Docker

Build:

```bash
docker build -t neo-collectors .
```

Execucao com config montada:

```bash
docker run --rm \
  -e NEO4J_PASSWORD=secret \
  -v "$PWD/examples/config.sample.yml:/app/config.yml:ro" \
  neo-collectors \
  --config /app/config.yml --once
```

## Demo completa com Docker Compose

O arquivo [docker-compose.demo.yml](/home/garcez/neo_collectors/docker-compose.demo.yml) sobe:

- `prometheus`, raspando a si mesmo com a query `up`
- `neo4j`
- `collector`, usando [examples/config.demo.yml](/home/garcez/neo_collectors/examples/config.demo.yml)

Suba a demo:

```bash
docker compose -f docker-compose.demo.yml up --build
```

Depois, abra o Neo4j Browser em `http://localhost:7474` e rode:

```cypher
MATCH (n:Entity)
RETURN n
LIMIT 25
```

## Observacoes de robustez

- O `node_uid` usa UUIDv5 deterministico com base em `type + name`.
- O `rel_uid` usa UUIDv5 deterministico com base em `type + source + target`.
- Os writes sao feitos em lote por job.
- Em caso de erro de resolucao de uma amostra individual, a amostra e ignorada e o restante do job continua.
- Para ambientes maiores, vale considerar constraints por tipo no Neo4j para reforcar unicidade por `name`.
- Para desenvolvimento local, o Browser continua em `7474`, mas a aplicacao escreve pelo protocolo Bolt na `7687`.
