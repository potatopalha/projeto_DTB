# Regras para agentes de IA

Este arquivo define como agentes de IA devem analisar e modificar o projeto
Gerador de Databook Técnico.

## Documentos de referência

Antes de alterar o código, o agente deve ler:

1. `specs.md`, que define o comportamento funcional esperado.
2. `readme.md`, que define o uso operacional da ferramenta.
3. O código e os testes relacionados à área da mudança.
4. Relatar ao usuário as alterações que serão feitas e aguardar a aprovação humana

Se houver conflito entre a implementação atual e `specs.md`, o agente deve
relatar a divergência e pedir autorização do usuário para decidir se ela deve ser corrigida.

## Proteção de dados

- `data/raw/` contém documentos reais de entrada e deve ser tratado como
  confidencial.
- Nunca ler, copiar, mover, resumir, versionar ou anexar documentos de
  `data/raw/` em uma resposta, teste, fixture, log ou commit.
- Não criar testes usando PDFs ou documentos reais.
- Testes devem usar somente arquivos fictícios, sintéticos e pequenos,
  preferencialmente criados durante a própria execução do teste.
- Não adicionar PDFs reais ao repositório.
- Não incluir nomes, caminhos, conteúdo ou metadados de documentos reais em
  mensagens de erro, documentação ou exemplos.
- `data/raw/` está no `.gitignore`; não remover essa regra.

## Regras para alterações

- Não modificar PDFs considerados como entrada. A pasta de saída escolhida
  é excluída das entradas e permite substituir os quatro arquivos de saída
  com nomes fixos e reutilizar o temporário `Databook_Final.tmp.pdf`, conforme
  `specs/specs.md`.
- Não alterar o contrato público de `gerar_databook` ou `validar_databook`
  sem atualizar `specs.md`, `readme.md` e os testes afetados.
- Preservar a ordem determinística dos documentos.
- Preservar as validações de quantidade de páginas, índice, renderização e
  rodapé, salvo se houver uma justificativa documentada.
- Não silenciar erros de leitura de PDFs.
- Não introduzir processamento recursivo sem atualizar o escopo formal.
- Não alterar a estrutura de pastas esperada sem atualizar a especificação.
- Não sobrescrever arquivos considerados como entrada. A única restrição
  de localização da saída é não coincidir com a raiz de entrada; não exigir
  controle de integridade, pasta vazia ou relatórios anteriores.
- Mudanças não relacionadas ao objetivo da tarefa devem ser relatadas ao
  usuário e só devem ser implementadas com autorização humana. 
- Manter mensagens e relatórios compreensíveis em português.
- Qualquer informação faltante no prompt necessária para execução de uma tarefa deve
  ser solicitada ao usuário, bem como qualquer dúvida que o agente de IA tiver.
- Os testes existentes devem continuar reproduzíveis e funcionar como uma
  referência estável. Não devemos mudar suas expectativas apenas para fazer uma refatoração passar.

## Fluxo obrigatório de trabalho

1. Identificar o requisito e a regra de `specs.md` envolvida.
2. Inspecionar o código, os testes e os pontos de chamada relevantes.
3. Descrever no plano a mudança esperada.
4. Exibir o plano para o usuário humano e solicitar sua revisão antes
   de qualquer implementação, alteração de arquivos ou no código.
5. Implementar a menor alteração suficiente.
6. Criar ou atualizar testes usando apenas dados fictícios.
7. Executar os testes relacionados à mudança.
8. Executar validações adicionais proporcionais ao risco, especialmente no
   fluxo de geração de PDF.
9. Relatar arquivos modificados, comandos executados e resultados.

## Critérios de conclusão

Uma alteração não deve ser considerada concluída somente porque o código
parece correto. O agente deve informar:

- Qual comportamento foi alterado.
- Qual teste ou validação comprova o comportamento.
- Se houve alguma limitação ou verificação que não pôde ser executada.
- Se a documentação precisou ser atualizada.

## Testes e exemplos

Os exemplos devem usar estruturas fictícias, como `Fabricante Teste` e
documentos sintéticos. O agente não deve depender de arquivos presentes em
`data/raw/` para executar testes, validar o código ou explicar seu resultado.
