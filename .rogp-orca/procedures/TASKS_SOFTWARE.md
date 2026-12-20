# Tarefas de software

Cada seção é carregada sozinha pelo pacote de tarefa (`rogp_context.py pack <tarefa>`). O pacote acrescenta os trechos do projeto encontrados pela busca; confirme no arquivo citado antes de alterar.

## corrigir-defeito

Quando usar: um comportamento observado diverge do esperado e há como reproduzir.

1. Escreva a reprodução mínima: entrada, comando e saída observada. Sem reprodução, registre o que falta e pare.
2. Localize o fluxo afetado pelo índice (`search "<sintoma>"`) e leia o teste mais próximo do ponto de entrada.
3. Transforme a reprodução num teste que falha pelo motivo certo, no mesmo nível do fluxo normal (não um mock do defeito).
4. Corrija a causa, não o sintoma. Se a causa estiver em contrato compartilhado, siga a revisão de impacto.
5. Rode o teste novo, a suíte do módulo e a verificação do projeto listada no mapa.

Prova de aceite: o teste novo falha no commit anterior e passa no commit da correção; o comando e o resultado ficam no checkpoint.
Armadilhas: corrigir só o caso reproduzido quando a mesma regra existe em outro ponto; ajustar o teste para passar sem mudar o comportamento.

## implementar-mudanca

Quando usar: há um brief com objetivo, fluxo afetado e critério de aceite.

1. Releia o brief e a decisão (ADR) que governa o módulo; se não houver, registre a decisão antes de codificar algo irreversível.
2. Liste os arquivos que mudam e quem os consome. Mudança em interface pública passa pela revisão de impacto.
3. Escreva primeiro o teste de aceite pelo fluxo normal do usuário ou do chamador.
4. Implemente em passos pequenos, cada um com a suíte verde e um commit descritivo.
5. Atualize documentação e glossário quando um termo novo entrar no código ou na interface.

Prova de aceite: o teste de aceite do brief passa, a suíte completa passa e o PR descreve como verificar.
Armadilhas: ampliar o escopo além do brief; deixar flag ou caminho antigo sem data de remoção.

## revisar-pr

Quando usar: revisar um PR próprio ou de outro agente antes do merge.

1. Leia o objetivo do PR e o brief ligado. Confira se o diff entrega isso e nada além.
2. Rode os testes localmente na branch atualizada com a base; não confie só no CI de um commit antigo.
3. Procure por: contrato alterado sem consumidor atualizado, erro engolido, dado pessoal ou segredo em código ou log, teste que não falharia sem a mudança.
4. Para cada problema, cite arquivo e linha e descreva a falha concreta (entrada → resultado errado).

Prova de aceite: lista de achados verificados ou aprovação com o comando de verificação executado e seu resultado.
Armadilhas: aprovar pelo resumo do autor; comentar estilo quando há defeito de comportamento por resolver.

## atualizar-dependencia

Quando usar: atualizar biblioteca, runtime ou ferramenta de build.

1. Leia as notas de versão entre a versão atual e a alvo; anote mudanças incompatíveis que tocam o projeto.
2. Atualize uma dependência por commit, com o lockfile correspondente.
3. Rode build, testes e o fluxo principal da aplicação; compare avisos novos.
4. Registre no checkpoint a versão anterior, a nova e o comando de reversão.

Prova de aceite: build e testes verdes com a versão nova e reversão testada ou descrita.
Armadilhas: atualizar várias dependências juntas e não saber qual quebrou; aceitar aviso de depreciação sem registrar prazo.
