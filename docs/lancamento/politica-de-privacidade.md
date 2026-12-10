# Política de Privacidade do Sentinel

> **RASCUNHO — revisar com advogado antes de publicar**
>
> Itens marcados [A CONFIRMAR] ou [A DEFINIR] dependem de decisão do fundador ou de validação jurídica. Rascunho de 10/12/2026.

## 1. Resumo

- Para os dados dos contatos (leads) que estão no HubSpot de um cliente, o cliente é o **controlador** e o Sentinel é **operador**. Tratamos esses dados só para fazer o que o cliente contratou.
- Para os dados de conta e de cobrança dos nossos clientes, o Sentinel é **controlador**.
- Não guardamos a lista de sócios das empresas. Não usamos dados de clientes para treinar IA. Quando o app é desinstalado, apagamos os dados.

## 2. Quem somos

[RAZÃO SOCIAL], CNPJ [CNPJ], [ENDEREÇO]. Encarregado de dados (art. 41 da LGPD): [E-MAIL DO ENCARREGADO].

[A CONFIRMAR com advogado: a Resolução CD/ANPD nº 2/2022 dispensa o agente de pequeno porte de indicar encarregado, desde que mantenha um canal de contato. Mas a dispensa não vale para tratamento de alto risco (art. 4º da resolução), e o uso de IA com decisão automatizada pode entrar nessa categoria. Recomendação: manter o encarregado indicado.]

## 3. Os dois papéis

| Dados | Papel do Sentinel | Quem decide finalidade e base legal |
|---|---|---|
| Contatos (leads) no HubSpot do cliente e dados de empresa ligados a eles | Operador | O cliente |
| CSV de leads enviado para backtest antes da contratação | Operador | O interessado que enviou |
| Conta, cobrança, suporte, registros de acesso | Controlador | O Sentinel |
| Pessoas que abordamos para apresentar o Sentinel | Controlador | O Sentinel |

## 4. Dados de contatos do cliente (Sentinel como operador)

### 4.1. O que tratamos

- **E-mail do contato**, lido para extrair o domínio. (guardamos só o domínio; o e-mail completo é descartado ao fim do processamento)
- **Nome da empresa** registrado no contato.
- **CNPJ**, quando vem de um campo opcional do formulário ou é encontrado pelo Sentinel.
- **Identificadores do HubSpot**: do contato e do dono do contato, para gravar o resultado e criar a tarefa.
- **Dados públicos da Receita Federal** sobre a empresa: porte, CNAE, situação cadastral, data de abertura, capital social e enquadramento como MEI. No caso de MEI, o nome empresarial costuma incluir o nome da pessoa, por isso tratamos esses dados como pessoais.
- **Quadro de sócios (QSA)**: consultado só para marcar se o lead é sócio da empresa. A lista não é armazenada; fica gravado apenas o resultado (sim ou não). A comparação usa o nome do contato (lido do HubSpot), que também não é armazenado nem enviado à IA.
- **Páginas públicas do site da empresa** (rodapé e política de privacidade), lidas para encontrar o CNPJ.
- **Resultado**: score, faixa (HOT, WARM ou COLD), motivo e fonte do CNPJ, gravados no contato.

Não tratamos dados pessoais sensíveis.

### 4.2. Para quê

Uma finalidade só: pontuar e priorizar leads para o time comercial do cliente, conforme o perfil de cliente ideal que ele definiu.

### 4.3. Base legal

Quem escolhe a base legal é o cliente, como controlador. Em prospecção entre empresas, as bases mais comuns do art. 7º da LGPD são:

- **Legítimo interesse (inciso IX):** o cliente tem interesse legítimo em saber se a empresa que o procurou combina com o que ele vende. Exige usar só os dados necessários, respeitar o que o titular razoavelmente espera e registrar uma avaliação de balanceamento (art. 10).
- **Procedimentos preliminares a contrato (inciso V):** quando o próprio contato pediu orçamento ou demonstração.

Os dados da Receita são de acesso público. Mesmo assim, o tratamento precisa respeitar a finalidade, a boa-fé e o interesse público que justificaram a sua divulgação (art. 7º, §3º).

### 4.4. O que não fazemos

Não vendemos dados, não usamos dados de contatos para finalidades próprias, não cruzamos dados de clientes diferentes e não usamos nada disso para treinar modelos de IA.

### 4.5. Backtest por CSV

Antes da contratação, o interessado pode nos enviar um CSV de leads antigos com a indicação de ganho ou perdido. Pedimos o mínimo: domínio do e-mail, nome da empresa, CNPJ se houver e ganho/perdido, sem nome ou e-mail completo das pessoas. Usamos o arquivo só para gerar o relatório e o apagamos em até [7] dias depois de entregá-lo. [A CONFIRMAR: colunas que o CLI aceita; onde o arquivo é processado e guardado durante esse prazo]

## 5. Dados de conta e cobrança (Sentinel como controlador)

| Dados | Finalidade | Base legal (art. 7º da LGPD) |
|---|---|---|
| Nome, e-mail e telefone de quem instala ou contrata | Criar e gerir a conta, suporte, avisos de serviço | Execução de contrato (V) |
| Razão social, CNPJ, endereço, dados de pagamento por Pix ou boleto | Cobrança e nota fiscal | Execução de contrato (V) e obrigação legal (II) |
| Tokens de acesso OAuth do HubSpot | Acessar a conta HubSpot autorizada pelo cliente | Execução de contrato (V) |
| Registros de acesso (IP, data e hora) | Segurança e guarda exigida pelo Marco Civil da Internet (art. 15 da Lei nº 12.965/2014) | Obrigação legal (II) |
| Mensagens de suporte | Atender e corrigir problemas | Execução de contrato (V) |
| Nome, cargo, empresa e canal público de profissionais abordados para conhecer o Sentinel | Apresentar o produto | Legítimo interesse (IX) |

Explicando rápido: **execução de contrato** cobre o que é preciso para prestar o serviço contratado; **obrigação legal** cobre o que a lei manda guardar, como documentos fiscais e registros de acesso; **legítimo interesse** cobre usos esperados e de baixo impacto, como apresentar o produto a um profissional da área, sempre com opção de pedir para não ser mais contatado.

## 6. Com quem compartilhamos (suboperadores)

| Fornecedor | Para quê | Dados envolvidos | Local | Garantias |
|---|---|---|---|---|
| HubSpot, Inc. | CRM do próprio cliente: origem dos contatos e destino do resultado | Dados do contato, propriedades gravadas pelo Sentinel, tarefas | Data center da conta do cliente (EUA ou UE) [A CONFIRMAR] | Contratado pelo cliente; o Sentinel acessa via OAuth com as permissões concedidas |
| Google LLC: API do Gemini, plano pago | Agente de IA que compara a empresa com o ICP | Dados públicos da empresa, CNPJ, ICP do cliente (confirmado no código em 10/12/2026: domínio do e-mail e dados públicos da Receita — razão social, nome fantasia, situação, porte, CNAE, data de abertura, capital social, UF e município; nunca o nome nem o e-mail do contato) | EUA ou outros países onde o Google processa [A CONFIRMAR] | Termos adicionais da Gemini API (ver abaixo) |
| BrasilAPI | Consulta pública de CNPJ | Número do CNPJ | [A CONFIRMAR] | Projeto comunitário, sem contrato de tratamento de dados [A CONFIRMAR] |
| CNPJá (API aberta) | Consulta pública de CNPJ | Número do CNPJ | [A CONFIRMAR] | [A CONFIRMAR: termos de uso da API aberta] |
| ReceitaWS | Consulta pública de CNPJ | Número do CNPJ | [A CONFIRMAR] | [A CONFIRMAR: termos de uso] |
| Hospedagem [A DEFINIR] | Servidores e banco de dados | Todos os dados tratados pelo Sentinel | [A DEFINIR] | [A DEFINIR] |
| Meio de pagamento [A DEFINIR] | Emissão de Pix e boleto | Dados de cobrança do cliente (não envolve dados de leads) | [A DEFINIR] | [A DEFINIR] |
| E-mail de suporte [A DEFINIR] | Comunicação com clientes | Dados de conta e mensagens | [A DEFINIR] | [A DEFINIR] |

**Sobre o Google Gemini.** Usamos a API paga. Segundo os Termos Adicionais da Gemini API (https://ai.google.dev/gemini-api/terms), nos Serviços Pagos o Google não usa os prompts nem as respostas para melhorar seus produtos, e os registra por tempo limitado apenas para detectar violações da sua política de uso e cumprir exigências legais. A API só conta como Serviço Pago quando acessada por um projeto do Google Cloud com faturamento ativo. [A CONFIRMAR: reler a versão vigente antes de publicar. Consulta feita em 10/12/2026 por busca; a versão mais recente encontrada vale desde 23/03/2026 e não foi lida na íntegra. Confirmar também que a chave usada pertence a um projeto com faturamento ativo e se se aplica o Data Processing Addendum do Google como operador.]

Avisamos os clientes com [30] dias de antecedência antes de incluir ou trocar um suboperador.

## 7. Transferência internacional

Parte dos dados pode ser tratada fora do Brasil: pelo Google (Gemini), pelo HubSpot conforme o data center da conta do cliente e, dependendo do provedor escolhido, pela hospedagem. Essas transferências se apoiam no art. 33 da LGPD, com o mecanismo previsto na Resolução CD/ANPD nº 19/2024, em regra as cláusulas-padrão contratuais aprovadas pela ANPD ou garantias equivalentes oferecidas pelo fornecedor. [A CONFIRMAR com advogado: o mecanismo aplicável a cada fornecedor e se os contratos deles já incorporam as cláusulas-padrão da ANPD]

## 8. Por quanto tempo guardamos

| Dados | Prazo |
|---|---|
| Dados de contatos (operador) | Enquanto o app estiver instalado e o contrato ativo. Apagados em até [30] dias após a desinstalação ou o encerramento; cópias de backup expiram em até [N] dias. [A CONFIRMAR: mecanismo técnico que detecta a desinstalação e dispara a exclusão] |
| Tokens OAuth do HubSpot | Apagados na desinstalação. (no momento em que a desinstalação é detectada: em até 15 minutos, ou na hora, se a desconexão for feita pelo Sentinel) |
| Quadro de sócios (QSA) | Não armazenado. Usado só durante a consulta. |
| CSV do backtest | Até [7] dias após a entrega do relatório. |
| Dados de conta e suporte | Enquanto durar o contrato e depois pelo prazo necessário para o exercício regular de direitos. [A CONFIRMAR: prazo] |
| Dados fiscais | Pelo prazo da legislação tributária. [A CONFIRMAR com contador: em geral 5 anos] |
| Registros de acesso | 6 meses (art. 15 do Marco Civil da Internet). |
| Dados de prospecção | Até o pedido de exclusão ou [12] meses sem interação. [A CONFIRMAR] |

O que o Sentinel já gravou no HubSpot do cliente (score, faixa, motivo, fonte do CNPJ) fica no HubSpot do cliente, que decide se mantém ou apaga. Depois da desinstalação, o Sentinel perde acesso à conta e não consegue apagar esses campos.

## 9. Segurança

- Tokens OAuth do HubSpot criptografados em repouso. [A CONFIRMAR: algoritmo e onde fica a chave]
- Conexões criptografadas (TLS). [A CONFIRMAR]
- Acesso aos sistemas restrito ao fundador, com autenticação em dois fatores. [A CONFIRMAR: 2FA em todos os painéis]
- Separação dos dados por cliente. [A CONFIRMAR]
- Backups periódicos. [A CONFIRMAR: frequência, criptografia e retenção]
- Minimização: o QSA não é armazenado e pedimos o mínimo de dados no backtest.
- Senhas e chaves fora do código-fonte.

## 10. Incidentes de segurança

- **Dados de contatos (operador):** avisamos o cliente em até [48 horas] depois de confirmar o incidente, com as informações disponíveis. Cabe ao cliente, como controlador, comunicar a ANPD e os titulares. Ajudamos com o que for preciso.
- **Dados de conta (controlador):** comunicamos a ANPD e os titulares afetados quando o incidente puder causar risco ou dano relevante, no prazo da Resolução CD/ANPD nº 15/2024 (3 dias úteis). [A CONFIRMAR com advogado: se o prazo é contado em dobro para agente de pequeno porte]

## 11. Direitos dos titulares

A LGPD (art. 18) garante confirmação do tratamento, acesso, correção, anonimização, bloqueio ou eliminação, portabilidade, informação sobre compartilhamento e revogação do consentimento, quando for o caso.

- **Se você é um lead de um cliente do Sentinel:** fale com a empresa que recebeu os seus dados, porque é ela quem decide sobre eles. Se o pedido chegar a nós, encaminhamos ao cliente em até [5] dias úteis e o ajudamos a responder.
- **Revisão de decisão automatizada (art. 20):** o score é uma priorização comercial feita com apoio de IA. Quem pede revisão deve procurar a empresa que usou o score.
- **Se você é cliente ou foi abordado por nós:** escreva para [E-MAIL DO ENCARREGADO]. Respondemos em até [15] dias. [A CONFIRMAR]

## 12. Site e cookies

[A CONFIRMAR: se haverá site com formulário, ferramenta de análise ou cookies de terceiros. Se houver, descrever aqui.]

## 13. Mudanças nesta política

Avisamos os clientes por e-mail com 30 dias de antecedência antes de mudanças relevantes. A data da última atualização fica no topo.

## 14. Contato

Encarregado: [E-MAIL DO ENCARREGADO]. Endereço: [ENDEREÇO].
