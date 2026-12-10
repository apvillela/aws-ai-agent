# Exemplos de motivo (sem IA)

Vinte motivos reais gerados pelo caminho determinístico do Sentinel, sem chamar o Gemini, para leads da amostra 2 (`data/h1/amostra2.csv`: e-mails de contato publicados por PMEs B2B em catálogos de feiras e diretórios industriais, mais e-mails pessoais fictícios). ICP usado: o ICP de exemplo (`app/scoring.py`, `DEFAULT_ICP`), que um cliente real troca pelo dele na call de implantação.

Reproduzir: `docker compose run --rm -v "$PWD:/srv" worker python scripts/backtest.py data/h1/amostra2.csv --cache data/cache/cnpj_cache2.json` grava em `data/h1/amostra2_ranking.csv` o motivo de cada um dos 100 leads (sem o cache, consulta de novo as fontes públicas). É o mesmo texto que vai para a propriedade *Sentinel: motivo* no HubSpot.

Os nomes de empresas e CNPJs são dados públicos da Receita. Os e-mails pessoais (`leadNNN.teste@...`) são fictícios.

## 1. Avplas Embalagens

Domínio do e-mail: `avplas.com`. Tipo na amostra: email diferente do site. Resultado: quente, nota 97.

> Lead quente (97/100). Avplas Embalagens é uma empresa de pequeno porte, ativa há 7 anos, com capital social de R$ 4,4 mi. A atividade principal, fabricação de embalagens de material plástico (CNAE 2222-6/00), está no seu perfil de cliente ideal (indústria de plástico e borracha). CNPJ 34.890.357/0001-04 confirmado pela política de privacidade do site. Ligue hoje.

## 2. Consistem Sistemas Ltda

Domínio do e-mail: `consistem.com.br`. Tipo na amostra: media. Resultado: quente, nota 97.

> Lead quente (97/100). Consistem Sistemas Ltda é uma empresa de porte Demais (nem ME, nem EPP), ativa há 40 anos, com capital social de R$ 1,2 mi. A atividade principal, desenvolvimento e licenciamento de programas de computador não-customizáveis (CNAE 6203-1/00), está no seu perfil de cliente ideal (tecnologia da informação). CNPJ 79.500.385/0001-06 confirmado pelo registro.br (titular do domínio) e pelo rodapé do site. Ligue hoje.

## 3. Sanches & Sanches Produtos Importados Ltda

Domínio do e-mail: `sanchesrodos.com.br`. Tipo na amostra: pme site proprio. Resultado: quente, nota 97.

> Lead quente (97/100). Sanches & Sanches Produtos Importados Ltda é uma empresa de porte Demais (nem ME, nem EPP), ativa há 20 anos, com capital social de R$ 2,4 mi. A atividade principal, fabricação de artigos de metal para uso doméstico e pessoal (CNAE 2593-4/00), está no seu perfil de cliente ideal (indústria de produtos de metal). CNPJ 08.170.684/0001-81 confirmado pelo registro.br (titular do domínio). Ligue hoje.

## 4. Krunn Ltda

Domínio do e-mail: `krunn.com.br`. Tipo na amostra: email diferente do site. Resultado: quente, nota 92.

> Lead quente (92/100). Krunn Ltda é uma empresa de pequeno porte, ativa há 18 anos, com capital social de R$ 94 mil. A atividade principal, comércio atacadista de ferragens e ferramentas (CNAE 4672-9/00), está no seu perfil de cliente ideal (comércio atacadista). CNPJ 10.795.632/0001-42 confirmado pelo registro.br (titular do domínio) e pelo rodapé do site. Ligue hoje.

## 5. Haramaq

Domínio do e-mail: `haramaq.com.br`. Tipo na amostra: pme site proprio. Resultado: quente, nota 92.

> Lead quente (92/100). Haramaq é uma empresa de porte Demais (nem ME, nem EPP), ativa há 24 anos, com capital social de R$ 100 mil. A atividade principal, fabricação de cabines, carrocerias e reboques para caminhões (CNAE 2930-1/01), está no seu perfil de cliente ideal (indústria automotiva). CNPJ 05.113.116/0001-50 confirmado pelo registro.br (titular do domínio). Ligue hoje.

## 6. Futurize Automacao Industrial Ltda

Domínio do e-mail: `ftz.com.br`. Tipo na amostra: media. Resultado: quente, nota 82.

> Lead quente (82/100). Futurize Automacao Industrial Ltda é uma empresa de pequeno porte, ativa há 23 anos. A atividade principal, fabricação de máquinas e equipamentos para as indústrias do vestuário, do couro e de calçados, peças e acessórios (CNAE 2864-0/00), está no seu perfil de cliente ideal (indústria de máquinas). CNPJ 06.256.066/0001-23 confirmado pelo e-mail cadastrado na Receita e pelo registro.br (titular do domínio). Ligue hoje.

## 7. Tnah Digital

Domínio do e-mail: `tnah.com.br`. Tipo na amostra: email diferente do site. Resultado: quente, nota 77.

> Lead quente (77/100). Tnah Digital é uma empresa de porte Demais (nem ME, nem EPP), ativa há 19 anos, com capital social de R$ 362 mil. Uma atividade secundária está no seu perfil de cliente ideal (tecnologia da informação); a principal é fabricação de aparelhos e equipamentos de medida, teste e controle. CNPJ 09.205.735/0001-26 confirmado pelo registro.br (titular do domínio). Ligue hoje.

## 8. Drausuisse Brasil Comercio e Locacao de Unidades Hidraulicas Inteligentes S.A

Domínio do e-mail: `drausuisse.com.br`. Tipo na amostra: media. Resultado: quente, nota 77.

> Lead quente (77/100). Drausuisse Brasil Comercio e Locacao de Unidades Hidraulicas Inteligentes S.A é uma empresa de porte Demais (nem ME, nem EPP), ativa há 8 anos, com capital social de R$ 200 mil. Uma atividade secundária está no seu perfil de cliente ideal (indústria de máquinas); a principal é aluguel de outras máquinas e equipamentos comerciais e industriais não especificados anteriormente, sem operador. CNPJ 31.180.635/0001-41 confirmado pelo registro.br (titular do domínio). Ligue hoje.

## 9. Eclipse Sul Manutencao e Comercio

Domínio do e-mail: `eclipsesul.com.br`. Tipo na amostra: email diferente do site. Resultado: morno, nota 69.

> Lead morno (69/100). Eclipse Sul Manutencao e Comercio é uma microempresa, ativa há 15 anos, com capital social de R$ 200 mil. Uma atividade secundária está no seu perfil de cliente ideal (comércio atacadista); a principal é manutenção e reparação de outras máquinas e equipamentos para usos industriais não especificados anteriormente. CNPJ 15.227.316/0001-98 confirmado pelo registro.br (titular do domínio). Vale um contato para qualificar.

## 10. TOP Assessoria

Domínio do e-mail: `topindustria.com.br`. Tipo na amostra: email diferente do site. Resultado: morno, nota 69.

> Lead morno (69/100). TOP Assessoria é uma microempresa, ativa há 26 anos, com capital social de R$ 100 mil. Uma atividade secundária está no seu perfil de cliente ideal (indústria de produtos de metal); a principal é fabricação de produtos de papel, cartolina, papel cartão e papelão ondulado para uso comercial e de escritório, exceto formulário contínuo. CNPJ 03.952.218/0001-34 confirmado pelo registro.br (titular do domínio). Vale um contato para qualificar.

## 11. CM Comandos Lineares Ltda

Domínio do e-mail: `cmcomandos.com.br`. Tipo na amostra: pme site proprio. Resultado: morno, nota 68.

> Lead morno (68/100). CM Comandos Lineares Ltda é uma empresa de porte Demais (nem ME, nem EPP), ativa há 43 anos, com capital social de R$ 1,1 mi. A atividade, fabricação de transformadores, indutores, conversores, sincronizadores e semelhantes, peças e acessórios (CNAE 2710-4/02), se parece com o seu perfil ideal: "Indústria de transformação: fabricação de máquinas,…". CNPJ 52.898.194/0001-98 confirmado pelo registro.br (titular do domínio). Vale um contato para qualificar.

## 12. Anin Industria e Comercio de Papel Ltda

Domínio do e-mail: `anin.ind.br`. Tipo na amostra: media. Resultado: morno, nota 60.

> Lead morno (60/100). Anin Industria e Comercio de Papel Ltda é uma empresa de porte Demais (nem ME, nem EPP), ativa há 34 anos, com capital social de R$ 25,0 mi. A atividade, fabricação de produtos de pastas celulósicas, papel, cartolina, papel-cartão e papelão ondulado não especificados anteriormente (CNAE 1749-4/00), se parece com o seu perfil ideal: "Indústria de transformação: fabricação de máquinas,…". CNPJ 39.285.002/0001-00 confirmado pelo registro.br (titular do domínio). Vale um contato para qualificar.

## 13. Glix

Domínio do e-mail: `glixquimica.com.br`. Tipo na amostra: pme site proprio. Resultado: morno, nota 54.

> Lead morno (54/100). Glix é uma empresa de pequeno porte, ativa há 24 anos, com capital social de R$ 40 mil. A atividade, fabricação de produtos de limpeza e polimento (CNAE 2062-2/00), se parece com o seu perfil ideal: "Indústria de transformação: fabricação de máquinas,…". CNPJ 05.603.999/0001-87 confirmado pelo registro.br (titular do domínio). Vale um contato para qualificar.

## 14. Slim 3D Tecnologia

Domínio do e-mail: `slim3d.com.br`. Tipo na amostra: pme site proprio. Resultado: frio: fora do perfil, nota 25.

> Lead frio (25/100). Slim 3D Tecnologia é uma empresa de porte Demais (nem ME, nem EPP), ativa há 8 anos, com capital social de R$ 50 mil. A atividade principal, comércio varejista especializado de equipamentos e suprimentos de informática (CNAE 4751-2/01), está fora do seu perfil (varejo). CNPJ 33.858.026/0001-24 confirmado pelo rodapé do site. Não priorize.

## 15. Casa Hanashiro

Domínio do e-mail: `hanashiro.com.br`. Tipo na amostra: pme site proprio. Resultado: frio: fora do perfil, nota 25.

> Lead frio (25/100). Casa Hanashiro é uma empresa de porte Demais (nem ME, nem EPP), ativa há 49 anos, com capital social de R$ 250 mil. A atividade principal, comércio varejista de outros produtos não especificados anteriormente (CNAE 4789-0/99), está fora do seu perfil (varejo). CNPJ 00.507.061/0001-40 confirmado pelo registro.br (titular do domínio). Não priorize.

## 16. MS Silos

Domínio do e-mail: `mssilos.com.br`. Tipo na amostra: pme site proprio. Resultado: frio: CNPJ não confirmado, nota 14.

> Lead frio (14/100). Não confirmamos o CNPJ de mssilos.com.br com segurança: sem registro.br, rodapé ou e-mail na Receita que batam, a nota usa só o que veio do HubSpot. Peça o CNPJ no formulário para confirmar a empresa.

## 17. New Eletric

Domínio do e-mail: `neweletric.eng.br`. Tipo na amostra: pme site proprio. Resultado: frio: CNPJ não confirmado, nota 14.

> Lead frio (14/100). Não confirmamos o CNPJ de neweletric.eng.br com segurança: sem registro.br, rodapé ou e-mail na Receita que batam, a nota usa só o que veio do HubSpot. Peça o CNPJ no formulário para confirmar a empresa.

## 18. Mainardi Representações

Domínio do e-mail: `hotmail.com`. Tipo na amostra: provedor generico. Resultado: frio: e-mail de provedor, nota 10.

> Lead frio (10/100). E-mail de provedor gratuito (hotmail.com) e nenhum CNPJ informado: pode ser uma pessoa física ou uma empresa pequena sem domínio próprio, e não há como confirmar qual. Peça o CNPJ antes de investir tempo.

## 19. Indústria Flecha (Flecha Têxtil)

Domínio do e-mail: `gmail.com`. Tipo na amostra: provedor generico. Resultado: frio: e-mail de provedor, nota 10.

> Lead frio (10/100). E-mail de provedor gratuito (gmail.com) e nenhum CNPJ informado: pode ser uma pessoa física ou uma empresa pequena sem domínio próprio, e não há como confirmar qual. Peça o CNPJ antes de investir tempo.

## 20. Lead sem empresa

Domínio do e-mail: `hotmail.com`. Tipo na amostra: pessoal ficticio. Resultado: frio: e-mail pessoal, nota 10.

> Lead frio (10/100). E-mail de provedor gratuito (hotmail.com) e nenhum CNPJ informado: pode ser uma pessoa física ou uma empresa pequena sem domínio próprio, e não há como confirmar qual. Peça o CNPJ antes de investir tempo.
