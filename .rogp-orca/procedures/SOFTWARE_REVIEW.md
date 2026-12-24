# Revisão de software

Antes de editar, identifique no manifesto, lockfile e build a linguagem, versão, framework e alvo de execução. Consulte os guias oficiais dessas versões e o módulo vizinho. Registre links, data, convenção e desvios no checkpoint. Repita ao mudar a stack. Combine os alvos de um produto híbrido.

## Convenção por alvo

| Alvo | Ponto de partida e prova |
| --- | --- |
| Python CLI | Módulos em snake_case, argumentos na entrada, regras isoladas de I/O, tests/test_modulo.py. Teste saída, código de retorno e efeitos em diretório temporário. |
| Web e API | Siga o gerador do framework. Em Rails, Order em app/models/order.rb e test/models/order_test.rb. Teste contrato, autorização por objeto, entrada inválida e migração reversível. |
| Desktop | Separe UI, estado e acesso ao sistema. Em Electron, main, preload e renderer com IPC mínimo. Teste remetente inválido, arquivo local e atualização assinada. |
| Mobile | Siga os módulos do SDK. No Android, UI e dados separados, domínio opcional, src/test e src/androidTest. Verifique permissões negadas, retomada, offline e armazenamento no dispositivo. |
| Embarcado | Separe lógica portátil dos drivers. Em Zephyr, src/, boards/, prj.conf e CMakeLists.txt. Teste no host e na placa identificada, incluindo limites de memória, perda de energia e recuperação. |

Para outro alvo, derive caminhos e testes do projeto mínimo oficial. Preserve a convenção local compatível. Documente exceções com motivo e condição de remoção. Não crie pastas vazias nem imponha MVC fora do framework.

## Rubrica de aceite

Marque cada linha como passa, falha ou N/A justificado por escopo. Anexe revisão, comando ou inspeção, resultado e caminho da evidência. Falha, ausência de prova ou verificação obrigatória indisponível bloqueia o aceite.

1. **Limites e SOLID.** Uma razão de mudança por módulo, nomes do domínio, dependências explícitas e interfaces pequenas nos limites de I/O. Extensões preservam o contrato, substitutos passam nos mesmos testes. Recuse ciclos, estado global mutável compartilhado, captura silenciosa de erro e abstração sem consumidor.
2. **TDD.** Para comportamento novo ou corrigido, reproduza a falha esperada antes da implementação, faça a menor mudança, refatore e rode novamente. Para refatoração pura, caracterize o comportamento antes. Cubra sucesso, erro e integração real relevante. Não enfraqueça asserts nem simule a regra testada.
3. **Segurança.** Mapeie dados, atores e fronteiras. Para cada referencial aplicável, registre versão, nível, cada ID, ameaça, controle, teste negativo e resultado ou motivo de exclusão. Revise todas as categorias do [Top 10 web](https://top10.owasp.org/) e [API](https://api-security.owasp.org/editions/2023/en/0x11-t10/) quando houver essas superfícies. Use [ASVS](https://asvs.owasp.org/) para requisitos web, [MASVS e MASTG](https://mas.owasp.org/) para mobile e [ISVS](https://owasp.org/projects/iot-security-verification-standard) para IoT. Em desktop e CLI inclua permissões, caminhos, IPC, integridade de pacotes e atualização. Uma varredura isolada não comprova conformidade.
4. **Execução segura.** Negue por padrão, valide entrada e destino antes de gravar, use parâmetros e privilégios mínimos. Proíba segredos em código ou logs, comandos montados com entrada externa, scripts remotos sem revisão, desativação de TLS ou do portão e operações destrutivas sem autorização e recuperação testada.
5. **Evolução e remoção.** Identifique consumidores, compatibilidade, dados, reversão e prazo de retirada. Ao remover, verifique referências, catálogo, configuração, testes e documentação. Prove instalação limpa e atualização quando aplicável.
6. **Verificação.** Confira o plano do portão local e rode-o. Compare linguagens e alvos com os passos de testes, lint, tipos e segurança. Complete lacunas com comandos nativos no gate.json e evidência de dispositivo quando exigida. Registre os passos ignorados.

## Produto com interface, contas ou dados

Aplique também estas linhas quando o projeto tiver telas, contas de usuário ou dados gravados. Valem as mesmas marcações da rubrica.

7. **Versão inteira.** Cada versão entrega um fluxo completo, do pedido do usuário ao painel que o opera, e vai para produção. Tela sem função, botão sem efeito, dado fictício e papel sem acesso bloqueiam a versão. Divida o escopo em versões menores em vez de publicar metade. Trabalhe pelo roteiro declarado do projeto, em ordem: detalhe, pesquise, desenhe, implemente, verifique, publique e meça um passo antes de abrir o próximo. Autorização de desenvolver não inclui autorização de publicar.
8. **Papéis e ciclo de vida.** Declare numa tabela, por papel e recurso, quem cria, lê, altera, arquiva e exclui. Toda operação tem persistência, autenticação e autorização no servidor, conferência de posse, registro de auditoria e teste de acesso negado. Quando excluir for impróprio, arquive ou anule e registre o motivo.
9. **Idiomas desde o início.** Nenhum texto visível fica fixo no código, inclusive rótulos de acessibilidade, erros, e-mails e notificações. A regra de negócio devolve códigos e a interface traduz. Datas, números, moeda e plural seguem o idioma. Teste a tela com texto cerca de um terço mais longo. O idioma principal pode ser o único publicado.
10. **Componentes.** Organize a interface em tokens, átomos, moléculas, organismos e páginas. Regra de negócio fica fora dos componentes. Reuse antes de criar e mostre cada componente com seus estados: vazio, carregando, erro, desativado e texto longo.
11. **Campos.** Peça só o necessário. Cada campo tem rótulo visível, tipo e teclado corretos, `autocomplete`, erro ao lado que diz como corrigir e preserva o que foi digitado. Endereço começa pelo código postal, completa estado, cidade e bairro, continua editável e aceita preenchimento manual quando a consulta falha. Lista longa tem busca que ignora acentos e funciona por teclado.
12. **Celular e acessibilidade.** Projete primeiro para 360 a 390 px de largura e confira no computador. Atenda à [WCAG 2.2](https://www.w3.org/TR/WCAG22/) nível AA, com teste automático e percurso por teclado. No percentil 75, busque LCP até 2,5 s, INP até 200 ms e CLS até 0,1, conforme [Core Web Vitals](https://web.dev/articles/vitals).
