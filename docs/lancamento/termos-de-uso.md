# Termos de Uso do Sentinel

> **RASCUNHO — revisar com advogado antes de publicar**
>
> Itens marcados [A CONFIRMAR] ou [A DEFINIR] dependem de decisão do fundador ou de validação jurídica. Rascunho de 10/12/2026.

## 1. Quem somos

O Sentinel é um serviço de [RAZÃO SOCIAL], microempresa inscrita no CNPJ [CNPJ], com sede em [ENDEREÇO] ("Sentinel" ou "nós"). Suporte: [E-MAIL DE SUPORTE]. Encarregado de dados: [E-MAIL DO ENCARREGADO].

## 2. Aceite e a quem se aplica

2.1. Estes termos valem entre o Sentinel e a empresa que instala o app na sua conta HubSpot ou contrata um plano ("Cliente"). Quem aceita declara ter poderes para representar o Cliente.

2.2. O Sentinel é um serviço para empresas e não é oferecido a consumidores. [A CONFIRMAR com advogado: redação sobre a relação ser empresarial e não de consumo]

2.3. Fazem parte destes termos a Política de Privacidade e o Acordo de Tratamento de Dados Pessoais (DPA).

2.4. Quando o app for instalado por uma agência parceira em nome do Cliente: [A CONFIRMAR: quem é o contratante e quem paga, o Cliente final ou a agência].

## 3. O serviço

3.1. A cada contato novo na conta HubSpot do Cliente, o Sentinel:

a) identifica a empresa pelo domínio do e-mail do contato;
b) procura o CNPJ com prova (e-mail cadastrado na Receita igual ao domínio, CNPJ no rodapé ou na política de privacidade do site da empresa, ou campo opcional do formulário), confere os dígitos verificadores, descarta CNPJ de agência e de gateway de pagamento e só grava quando a confiança é alta;
c) consulta dados públicos da Receita Federal sobre a empresa: porte, CNAE, situação cadastral, idade, capital social e enquadramento como MEI;
d) usa um agente de IA para comparar esses dados com o perfil de cliente ideal (ICP) informado pelo Cliente;
e) grava no contato um score de 0 a 100, uma faixa (HOT, WARM ou COLD), o motivo em português e a fonte do CNPJ;
f) cria uma tarefa para o dono do contato quando o lead é HOT.

3.2. Backtest. Na instalação, o Sentinel pode pontuar os leads dos últimos 90 dias da conta para mostrar o resultado. Antes da contratação, o interessado pode enviar um CSV de leads antigos com a indicação de ganho ou perdido; o Sentinel devolve um ranking com motivos e um resumo. O tratamento desse arquivo segue a Política de Privacidade e o DPA.

3.3. O Sentinel não é análise de crédito, não é cadastro de proteção ao crédito, não serve para decisões sobre contratação de pessoas e não garante resultado de vendas.

## 4. Natureza do score

4.1. O score é uma estimativa para ajudar o time comercial a decidir por onde começar. Ele usa IA e dados públicos de terceiros e pode errar.

4.2. A identificação do CNPJ pode falhar ou, em casos raros, apontar a empresa errada. Por isso a fonte fica registrada no contato, para conferência. O Cliente pode corrigir ou apagar qualquer propriedade gravada pelo Sentinel.

4.3. As decisões comerciais tomadas com base no score são do Cliente.

## 5. Teste, planos e pagamento

5.1. Teste de 14 dias a partir da instalação. Não há plano gratuito permanente. Ao fim do teste sem contratação: [A CONFIRMAR: o processamento é pausado com aviso; em quantos dias os dados são apagados].

5.2. Planos:

| Plano | Mensalidade | Leads processados por mês |
|---|---|---|
| Essencial | R$ 149 | até 1.000 |
| Pro | R$ 299 | até 3.000 |

Lead processado é cada contato novo enviado para pontuação, inclusive os sem CNPJ encontrado; o mesmo contato reenviado não conta de novo. Acima de 120% do plano, os novos leads ficam na fila de espera e são pontuados quando houver saldo (próximo dia ou mês).

5.3. Excedente. O Cliente tem tolerância de 20% acima do limite do plano. Quando o limite é atingido, o Sentinel avisa por e-mail. O Sentinel nunca bloqueia o processamento sem aviso prévio. [A CONFIRMAR: o que acontece acima de 120%: proposta de troca de plano, cobrança de excedente ou pausa com aviso]

5.4. Pagamento mensal por Pix ou boleto, com emissão de nota fiscal. [A CONFIRMAR: pré-pago ou pós-pago; dia de vencimento]

5.5. Atraso. Depois de [N] dias de atraso e de aviso por e-mail, o serviço pode ser suspenso. Durante a suspensão, os dados são mantidos por [N] dias. [A CONFIRMAR]

5.6. Plano fundador. Os 10 primeiros Clientes pagam 50% da mensalidade durante os primeiros 12 meses e depois passam ao preço de tabela vigente. [A CONFIRMAR: exige permanência mínima; o que acontece se o Cliente cancelar e voltar]

5.7. Reajuste anual pelo [IPCA], com aviso de 30 dias. [A CONFIRMAR]

## 6. Responsabilidades do Cliente

6.1. Ter base legal para tratar os dados dos seus contatos e informar os titulares, conforme a Lei nº 13.709/2018 (LGPD). Em relação a esses dados, o Cliente é o controlador e o Sentinel é o operador.

6.2. Definir o ICP com critérios de empresa (setor, porte, idade, capital social e similares). Não usar no ICP dados pessoais sensíveis (art. 5º, II, e art. 11 da LGPD) nem critérios discriminatórios.

6.3. Não usar o score para análise de crédito, decisões trabalhistas ou qualquer decisão que produza efeito jurídico sobre pessoas.

6.4. Manter a conta HubSpot ativa e as permissões concedidas ao app. (escopos pedidos: crm.objects.contacts.read, crm.objects.contacts.write e crm.schemas.contacts.write, este último só para criar as propriedades do Sentinel)

6.5. Não copiar, revender (salvo acordo de parceria), fazer engenharia reversa ou sobrecarregar o serviço.

## 7. Responsabilidades do Sentinel

7.1. Prestar o serviço descrito no item 3 com cuidado profissional.

7.2. Tratar os dados de contato apenas conforme as instruções do Cliente, nos termos do DPA.

7.3. Manter as medidas de segurança descritas no DPA.

7.4. Avisar com antecedência mudanças relevantes no funcionamento do serviço.

## 8. Dependência de terceiros

O Sentinel depende do HubSpot, da API do Google Gemini, de fontes públicas de CNPJ (BrasilAPI, CNPJá e ReceitaWS) e de um provedor de hospedagem [A DEFINIR]. Se algum deles ficar fora do ar ou mudar suas regras, o processamento pode atrasar ou ficar indisponível. O Sentinel não responde por falhas desses serviços, mas avisa o Cliente quando souber de uma interrupção prolongada.

## 9. Suporte e disponibilidade

9.1. Suporte assíncrono por e-mail em [E-MAIL DE SUPORTE], com resposta até o próximo dia útil. Não há atendimento por telefone nem plantão.

9.2. Não há garantia de disponibilidade mínima. [A CONFIRMAR: se haverá meta de disponibilidade, sem multa]

9.3. Manutenções programadas são avisadas com antecedência de [24 horas] sempre que possível.

## 10. Propriedade intelectual

10.1. O software, a marca e a documentação do Sentinel pertencem a [RAZÃO SOCIAL].

10.2. Os dados do Cliente e os resultados gravados no HubSpot do Cliente (score, faixa, motivo, fonte do CNPJ) pertencem ao Cliente.

10.3. Os dados do Cliente não são usados para treinar modelos de IA, nem pelo Sentinel nem pelo provedor de IA (ver Política de Privacidade).

10.4. Sugestões enviadas pelo Cliente podem ser usadas para melhorar o produto, sem obrigação de pagamento.

## 11. Limitação de responsabilidade

11.1. A responsabilidade total do Sentinel, por qualquer causa relacionada a estes termos, fica limitada ao valor pago pelo Cliente nos 12 meses anteriores ao fato que a originou.

11.2. O Sentinel não responde por danos indiretos, lucros cessantes, perda de negócio ou de oportunidade, nem por decisões comerciais tomadas com base no score.

11.3. Esses limites não se aplicam em caso de dolo nem nas hipóteses em que a lei não admite limitação. [A CONFIRMAR com advogado: como este teto convive com a responsabilidade do operador prevista nos arts. 42 a 44 da LGPD]

## 12. Cancelamento e encerramento

12.1. O Cliente pode cancelar a qualquer momento, sem multa, por e-mail ou desinstalando o app no HubSpot. O plano segue ativo até o fim do período já pago. [A CONFIRMAR: se há devolução proporcional]

12.2. O Sentinel pode encerrar o contrato com aviso de 30 dias, ou de imediato em caso de uso que viole estes termos ou a lei.

12.3. Na desinstalação ou no encerramento, os dados de contato tratados pelo Sentinel são apagados conforme o DPA. O que já foi gravado no HubSpot do Cliente continua lá, sob controle do Cliente.

## 13. Alterações

Mudanças nestes termos são avisadas por e-mail com 30 dias de antecedência. Se o Cliente não concordar, pode cancelar sem multa antes de a mudança valer.

## 14. Lei aplicável e foro

Estes termos seguem a lei brasileira. Fica eleito o foro da comarca de [CIDADE/UF]. [A CONFIRMAR com advogado]
