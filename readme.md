# Gerador de Databook Técnico

Ferramenta Python que reúne documentos técnicos em PDF em um único Databook,
com índice, divisórias de fabricantes, numeração de páginas e relatórios de
validação.

## Regra de proteção de dados

Documentos reais devem permanecer em `data/raw/`. Essa pasta é ignorada pelo
Git e não deve ser usada em testes, exemplos, fixtures ou diagnósticos.

Todo teste e exemplo deste projeto deve usar exclusivamente documentos
fictícios e sintéticos. Não adicione PDFs reais ao repositório e não copie
conteúdo de documentos reais para logs ou documentação.

## Requisitos

- Python 3.10 ou superior.
- Dependências listadas em `requirements.txt`.
- Tkinter apenas para a interface gráfica.

Em Linux/Ubuntu, caso o Tkinter não esteja instalado:

```bash
sudo apt install python3-tk
```

## Instalação

Crie e ative um ambiente virtual:

```bash
python -m venv .venv
source .venv/bin/activate
```

No Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

Instale as dependências:

```bash
python -m pip install -r requirements.txt
```

Para executar os testes automatizados, instale também as dependências de
desenvolvimento:

```bash
python -m pip install -r requirements-dev.txt
```

## Estrutura de entrada

A pasta raiz deve conter:

```text
databook/
├── 00_capa/
│   └── capa.pdf
├── 01_manuais/
│   └── manual.pdf
├── 02_projetos/
│   └── diagrama.pdf
├── 03_ensaios/
│   └── ensaio.pdf
├── 04_documentos_adicionais/
│   └── documento.pdf
└── Fabricante Teste/
    ├── (MOD-001) Manual ficticio.pdf
    └── (MOD-002) Catalogo ficticio.pdf
```

`00_capa` é obrigatória e precisa conter pelo menos um PDF válido. As pastas
`01_manuais`, `02_projetos` e `03_ensaios` são opcionais. Qualquer pasta de
primeiro nível que não seja reservada é tratada como fabricante.

Pastas iniciadas por `04_` são tratadas como documentos adicionais e entram
antes das seções de fabricantes.

O programa não percorre subpastas internas.

Pastas reservadas duplicadas, como `00_capa` e `00_CAPA`, causam erro de
estrutura ambígua. Empates na ordenação natural são resolvidos pelo caminho
em casefold e, depois, pelo caminho original em ordem lexicográfica.

## Nome dos documentos de fabricantes

O formato recomendado é:

```text
(MODELO) DESCRIÇÃO.pdf
```

Exemplo fictício:

```text
(MOD-001) Manual de instalação fictício.pdf
```

Quando o padrão não é encontrado, o documento ainda pode ser incluído, mas
será registrado em `Arquivos_Nao_Identificados.txt`.

## Execução pelo terminal

Usando a pasta de saída padrão `SAIDA`:

```bash
python source/dtb_gerador.py /caminho/para/databook
```

Definindo uma saída específica:

```bash
python source/dtb_gerador.py /caminho/para/databook --output /caminho/para/saida
```

Exemplo usando os documentos reais da pasta reservada de entrada e salvando
os resultados em `data/results`:

```bash
python source/dtb_gerador.py data/raw/cubiculo --output data/results
```

Sem argumentos, o programa tenta abrir a interface gráfica:

```bash
python source/dtb_gerador.py
```

## Saídas

Na pasta de saída são criados:

- `Databook_Final.pdf`: PDF final consolidado.
- `Arquivos_Nao_Processados.txt`: arquivos inválidos ou ignorados.
- `Arquivos_Nao_Identificados.txt`: PDFs de fabricantes fora do padrão de
  identificação.
- `Validacao_Databook.txt`: resultado das validações estruturais.

A saída pode ser qualquer pasta diferente da raiz de entrada. A comparação
considera os caminhos resolvidos, inclusive links para a mesma raiz.
Pastas existentes, seções reservadas, fabricantes, subpastas e destinos
externos são aceitos. Não é necessário usar uma pasta vazia nem preservar
relatórios ou controles de integridade de execuções anteriores.

Em uma nova execução, os quatro arquivos acima são substituídos. O nome
`Databook_Final.tmp.pdf` é reservado ao temporário de trabalho, que pode ser
substituído e removido durante a geração. Os demais arquivos da pasta são
preservados. Links nos arquivos de saída são substituídos sem alterar os
arquivos aos quais apontavam.

A pasta escolhida como saída é ignorada como entrada. Se for `00_capa`, a
geração falhará por falta da capa obrigatória entre as entradas. Subpastas
internas continuam sem ser percorridas. Um fabricante com o mesmo nome de
uma saída externa continua sendo processado normalmente.

## Ordem do PDF final

1. Capa principal.
2. Índice.
3. Manuais.
4. Projetos e diagramas.
5. Ensaios e testes.
6. Documentos `04_*`.
7. Capa de cada fabricante.
8. Documentos do respectivo fabricante.

## Validações realizadas

O programa verifica se:

- O PDF final existe e possui conteúdo.
- A quantidade de páginas é a esperada.
- As páginas têm dimensões válidas.
- O índice está presente.
- Páginas de amostra podem ser renderizadas.
- O rodapé completo `Página X de Y` está presente nas páginas amostradas,
  com número da página e total corretos, na faixa inferior de 60 pontos da
  página exibida. A verificação considera a rotação e a área de recorte;
  a mesma frase no corpo do documento não é aceita como rodapé.
- O PDF também pode ser lido pelo `pypdf`.

## Desenvolvimento seguro

Leia `AGENTS.md` antes de modificar o código. Testes e exemplos devem usar
somente dados fictícios. Nunca use arquivos de `data/raw/` como fixtures ou
como entrada de comandos de diagnóstico.

As pastas de teste devem ser temporárias ou conter apenas documentos
sintéticos pequenos. Arquivos gerados e documentos reais não devem ser
versionados.

O ponto de entrada continua sendo `source/dtb_gerador.py`, que mantém as
funções públicas de geração e validação. A janela Tkinter fica em
`source/dtb_gui.py` e recebe a função de geração como dependência. O módulo
`source/dtb_progress.py` contém os callbacks por contexto de execução e a
adaptação dos logs para a fila da interface. Os contadores da varredura são
criados por chamada; não são compartilhados entre execuções.

## Execução dos testes

Os testes usam apenas PDFs sintéticos criados durante a execução em diretórios
temporários. Nunca é necessário copiar documentos de `data/raw/` para os
testes.

Com o ambiente virtual ativado, execute toda a suíte com:

```bash
python -m pytest -q
```

Também é possível executar diretamente pelo ambiente virtual sem ativá-lo:

```bash
./.venv/bin/python -m pytest -q
```

Para executar apenas uma área específica:

```bash
python -m pytest -q tests/test_scan.py
python -m pytest -q tests/test_generation.py
python -m pytest -q tests/test_validation.py
```

A suíte cobre a leitura da estrutura, ordenação, geração do PDF, índice,
rodapé, relatórios, validação independente com PyMuPDF e `pypdf`, além do
processamento dos argumentos da linha de comando.

## Medição de desempenho com dados sintéticos

Execute a partir da raiz do projeto:

```bash
./.venv/bin/python -B benchmarks/benchmark_dtb.py --repeticoes 3 --output /tmp/dtb-benchmark.json
```

O destino JSON deve ser novo. Sem `--output`, o relatório é exibido no
terminal. O script não recebe pastas de entrada: cria e remove seus próprios
PDFs sintéticos em diretórios temporários, sem acessar `data/raw/`.

São comparados 240 documentos de uma página com quatro documentos de 60
páginas, distribuídos entre quatro fabricantes, além da capa principal.
Cada repetição usa um processo novo e verifica a validação final e os hashes
das entradas. O relatório registra tempos por etapa, mediana e intervalo do
tempo total, tamanhos dos PDFs base e final, versões e hash do código medido.

O tempo exclui a criação das entradas; o pico RSS inclui imports, criação
das entradas e processamento, abrangendo também memória das bibliotecas
nativas. A memória é informada quando `resource` está disponível. Os PDFs
contêm apenas texto simples; os resultados não representam documentos com
imagens ou desenhos complexos, e o cache de disco não é controlado.
