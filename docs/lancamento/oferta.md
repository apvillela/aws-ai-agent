<!-- RASCUNHO. Tirar todos os [A CONFIRMAR] antes de imprimir ou enviar. -->

# Sentinel

Score de leads B2B com IA para HubSpot Starter, feito para o Brasil.

## O problema

Chega lead novo no HubSpot e o vendedor não sabe por qual começar. Perde tempo com CPF e e-mail pessoal, com MEI, com empresa baixada ou inapta na Receita e com quem está fora do seu perfil de cliente. O lead scoring nativo do HubSpot só vem no Pro: Marketing Pro custa cerca de US$ 800/mês mais US$ 3.000 de onboarding; Sales Pro, US$ 90 a 100 por assento mais US$ 1.500. [A CONFIRMAR: preços vigentes da HubSpot na data de envio]

## O que o Sentinel faz

A cada contato novo no HubSpot:

1. Identifica a empresa pelo domínio do e-mail.
2. Acha o CNPJ com prova: e-mail cadastrado na Receita igual ao domínio, CNPJ no rodapé ou na política de privacidade do site, ou um campo opcional no formulário. Confere os dígitos verificadores, descarta CNPJ de agência e de gateway de pagamento e só grava quando a confiança é alta, dizendo onde achou.
3. Puxa os dados públicos da Receita: porte, CNAE, situação cadastral, idade, capital social e se é MEI.
4. Um agente de IA compara tudo isso com o seu perfil de cliente ideal.
5. Grava no contato: score de 0 a 100, faixa (HOT, WARM ou COLD), o motivo em português e a fonte do CNPJ.
6. Se o lead é HOT, cria uma tarefa para o dono do contato.

## A prova vem dos seus leads

Antes de pagar qualquer coisa, você exporta um CSV de leads antigos com uma coluna de ganho/perdido. Eu rodo o Sentinel nesse arquivo e devolvo o ranking com o motivo de cada nota e uma linha de resumo: "[X] dos seus [Y] negócios ganhos seriam HOT". Se o número não convencer, não tem por que seguir.

## Preço

| Plano | Mensalidade | Leads por mês |
|---|---|---|
| Essencial | R$ 149 | até 1.000 |
| Pro | R$ 299 | até 3.000 |

Passou do limite: 20% de folga, com aviso. Nunca bloqueio sem avisar. Pix ou boleto, com nota fiscal. Não existe plano grátis permanente. Existe o backtest acima, a pontuação dos seus leads dos últimos 90 dias na instalação e 14 dias de teste.

**Plano fundador:** os 10 primeiros clientes pagam metade no primeiro ano. R$ 74,50/mês no Essencial, R$ 149,50/mês no Pro. [A CONFIRMAR: exige permanência de 12 meses?]

## Para começar

- 20 minutos de conversa para eu entender quem é o seu cliente ideal.
- Um CSV de leads antigos com a coluna ganho/perdido. Não precisa de nome nem de e-mail completo da pessoa. [A CONFIRMAR: colunas mínimas que o CLI aceita; sugestão: domínio do e-mail, nome da empresa, CNPJ se houver, ganho/perdido]

## Perguntas frequentes

**Preciso mudar de plano no HubSpot?** Não. Funciona no Starter.

**E se ele achar o CNPJ errado?** Ele só grava com prova e registra a fonte no contato, então dá para conferir. CNPJ de agência de site ou de gateway de pagamento é descartado. Sem prova suficiente, não grava CNPJ nenhum. [A CONFIRMAR: como o lead é pontuado quando não há CNPJ]

**O que acontece com os dados?** O Sentinel usa o domínio do e-mail, o nome da empresa, o CNPJ e dados públicos da Receita. A lista de sócios serve só para marcar "o lead é sócio da empresa" e não é guardada. A IA é o Google Gemini pela API paga, que não treina com dados do cliente. Desinstalou o app, os dados são apagados.

**Quem dá suporte? Como cancelo?** O suporte é comigo, o fundador, por e-mail, com resposta até o próximo dia útil. Cancela quando quiser, sem multa. [A CONFIRMAR: regra de reembolso do mês corrente]

[SEU NOME] · [E-MAIL] · [SITE OU LINK DA AGENDA]
