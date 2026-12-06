# Especificação do projeto — Gerador de Databook Técnico

## 1. Objetivo

Gerar um único PDF técnico a partir de documentos PDF organizados em uma
estrutura de pastas conhecida, preservando as páginas originais e adicionando
índice, capas de fabricantes, paginação e relatórios de validação.

## 2. Escopo funcional

### Incluído

- Leitura de PDFs do primeiro nível das pastas de entrada.
- Validação inicial de abertura, senha e quantidade de páginas.
- Classificação por seção e fabricante.
- Ordenação natural e determinística dos arquivos.
- Extração de modelo e descrição a partir do nome do arquivo.
- Geração de capas A4 para fabricantes.
- Geração e estabilização iterativa do índice.
- Montagem do PDF final sem rasterizar ou redimensionar as páginas originais.
- Adição do rodapé `Página X de Y`.
- Validação estrutural, renderização amostral e leitura independente.
- Geração de relatórios de processamento.
- Execução por terminal e interface gráfica.

### Fora do escopo

- Leitura recursiva de subpastas.
- Conversão de arquivos que não sejam PDF.
- OCR.
- Desbloqueio de PDFs protegidos por senha.
- Alteração do conteúdo original das páginas.
- Interface web.
- Banco de dados ou armazenamento remoto.
- Upload de documentos.
- Uso de documentos reais em testes ou fixtures.

## 3. Regra de proteção de dados

`data/raw/` é reservado para PDFs e documentos reais de entrada. Essa pasta:

- Deve permanecer ignorada pelo Git.
- Não deve ser usada como fonte de testes.
- Não deve ser lida, copiada ou anexada em diagnósticos de agentes.
- Não deve ter seu conteúdo reproduzido em logs, exemplos ou documentação.

Testes e exemplos devem usar exclusivamente documentos fictícios e sintéticos,
preferencialmente gerados durante a execução dos testes em diretórios
temporários.

## 4. Entradas

A função principal recebe:

```text
gerar_databook(root_dir: Path, output_dir: Path) -> Path
```

### Pasta raiz

Deve existir e conter a pasta obrigatória `00_capa`.

### Pastas reconhecidas

| Pasta | Função | Obrigatoriedade |
|---|---|---|
| `00_capa` | Capa principal | Obrigatória |
| `01_manuais` | Manuais | Opcional |
| `02_projetos` | Projetos e diagramas | Opcional |
| `03_ensaios` | Ensaios e testes | Opcional |
| `04_*` | Documentos adicionais | Opcional |
| Demais pastas | Fabricantes | Opcional |

A comparação dos nomes das pastas é case-insensitive. A busca considera
somente o primeiro nível.

Mais de uma pasta correspondente à mesma seção reservada (`00_capa`,
`01_manuais`, `02_projetos` ou `03_ensaios`), após normalização de espaços e
maiúsculas/minúsculas, constitui estrutura ambígua e causa falha fatal.

Empates na ordenação natural são resolvidos pelo caminho textual em
casefold e, depois, pelo caminho textual original, em ordem lexicográfica.

### Arquivos aceitos

Somente arquivos cuja extensão seja `.pdf`, sem distinção entre maiúsculas e
minúsculas.

## 5. Convenção de metadados

Para documentos de fabricantes, o nome recomendado é:

```text
(MODELO) DESCRIÇÃO.pdf
```

O primeiro parêntese fornece o modelo. O texto restante fornece a descrição.

Se o padrão não for encontrado, o documento deve continuar sendo processado
quando o PDF for válido, mas deve ser registrado como não identificado.

## 6. Ordem de montagem

O PDF final deve seguir esta ordem:

1. Todos os PDFs válidos de `00_capa`.
2. Índice.
3. PDFs de `01_manuais`.
4. PDFs de `02_projetos`.
5. PDFs de `03_ensaios`.
6. PDFs das pastas `04_*`.
7. Para cada fabricante, em ordem natural:
   - uma capa gerada;
   - seus PDFs válidos.

## 7. Saídas

Na pasta de saída:

```text
Databook_Final.pdf
Arquivos_Nao_Processados.txt
Arquivos_Nao_Identificados.txt
Validacao_Databook.txt
```

O arquivo final deve conter o índice e o rodapé `Página X de Y`.

### Pasta de saída

A única restrição de localização é que a saída não coincida com a pasta
raiz de entrada, comparando os caminhos resolvidos. Essa condição causa
`ValueError` antes da criação de pastas ou gravação de arquivos.

Qualquer outra pasta pode ser usada, inclusive pastas existentes, seções
reservadas, fabricantes, pastas `04_*`, subpastas internas e destinos
externos. Não há exigência de pasta vazia, relatórios anteriores, hashes ou
controle de integridade. Os quatro arquivos de saída com nomes fixos são
substituídos em novas execuções. O nome `Databook_Final.tmp.pdf` é reservado
ao arquivo temporário de trabalho, que pode ser substituído e removido
durante a geração. Os demais arquivos são preservados.

A pasta selecionada como saída é ignorada como entrada, inclusive quando
corresponde a uma seção reservada. A exclusão usa o caminho resolvido, sem
excluir fabricantes apenas por terem o mesmo nome de uma saída externa.
Se `00_capa` for escolhida como saída, ela será excluída da entrada e a
geração falhará pela ausência da capa obrigatória entre os documentos de
entrada. A seleção da saída não introduz leitura recursiva.

Arquivos de saída que sejam links são substituídos na pasta selecionada,
sem alterar o conteúdo dos arquivos aos quais os links apontavam.

## 8. Regras de falha

- Pasta raiz inexistente: falha fatal.
- `00_capa` ausente: falha fatal.
- `00_capa` sem PDF válido: falha fatal.
- Nenhum PDF válido no conjunto de entrada: falha fatal.
- PDF protegido: ignorar e registrar.
- PDF corrompido ou ilegível: ignorar e registrar.
- PDF sem páginas: ignorar e registrar.
- Arquivo não-PDF: ignorar e registrar.
- Subpasta interna: ignorar e informar.
- PDF diretamente na raiz: não inserir e registrar.
- Fabricante sem PDFs válidos: ignorar e informar.
- Metadados fora do padrão: inserir com fallback e registrar.

## 9. Invariantes

Uma execução válida deve garantir que:

- Os PDFs considerados como entrada não sejam modificados. A pasta de
  saída é excluída das entradas, e seus arquivos com os quatro nomes de
  saída podem ser substituídos.
- A ordem de montagem seja determinística.
- O total de páginas montado seja igual ao total teórico.
- O índice seja recalculado até estabilizar.
- O arquivo final seja legível por PyMuPDF e `pypdf`.
- Todas as páginas tenham dimensões válidas.
- O índice seja detectável no PDF final.
- O rodapé completo `Página X de Y` seja detectável nas páginas amostradas,
  com X igual à posição da página e Y igual ao total efetivo do PDF. As
  palavras devem estar inteiramente na faixa inferior de 60 pontos da página
  exibida, considerando sua rotação e área de recorte. A mesma frase no
  corpo ou no cabeçalho não comprova a existência de rodapé.
- Os documentos não identificados sejam preservados e relatados.

## 10. Interfaces públicas

### `gerar_databook`

Executa o fluxo completo e retorna o caminho do PDF final. Pode retornar um
arquivo mesmo quando a validação termina com avisos; nesse caso o relatório de
validação deve indicar a reprovação.

### `validar_databook`

Recebe o PDF final, o total esperado e a posição inicial do índice. Retorna
`True` somente quando todas as validações forem aprovadas.

## 11. Critérios de aceitação

Uma mudança funcional será aceita quando:

1. O comportamento estiver alinhado com esta especificação.
2. Houver teste usando dados fictícios para o caso alterado.
3. Os testes existentes continuarem passando.
4. O README e esta especificação forem atualizados quando o contrato mudar.
5. Nenhum arquivo de `data/raw/` for usado, alterado ou adicionado ao Git.
6. O resultado da validação executada for informado.
