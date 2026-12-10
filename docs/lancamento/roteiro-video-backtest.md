# Roteiro: vídeo do backtest (2 minutos)

Gravação de tela com narração. Objetivo: mostrar que o Sentinel teria ordenado bem os leads antigos de uma empresa e levar o gestor a mandar o próprio CSV.

## Antes de gravar

- **Base:** usar uma base fictícia ou uma base de cliente com autorização por escrito. Borrar nomes e e-mails de pessoas. Se aparecerem razões sociais reais marcadas como COLD, borrar também. [A CONFIRMAR: qual base será usada]
- **Honestidade do teste:** dizer no vídeo que a coluna ganho/perdido não entra no cálculo do score, só na conferência. (confirmado: há um teste automático que embaralha a coluna de resultado e verifica que nenhuma nota muda)
- **Terminal:** fonte grande (18 pt ou mais), tema claro ou escuro com bom contraste, janela de 1920×1080. Esconder `.env`, chaves de API e histórico do shell.
- **Rodar uma vez antes** para saber quanto tempo leva. Na gravação, cortar a espera e mostrar na tela o tempo real.
- **Legendas:** muita gente assiste sem som.
- **Não mostrar** lista de sócios nem dados pessoais. A coluna de sócio, se aparecer, mostra só sim/não.

## Roteiro

| Tempo | Tela | Fala |
|---|---|---|
| 0:00–0:15 | Texto grande sobre fundo neutro: "Quantos dos seus negócios ganhos o seu time teria atacado primeiro?" | "Seu time está no HubSpot Starter? Então não tem lead scoring, isso só vem no Pro. Em dois minutos eu mostro quantos negócios ganhos de uma empresa o Sentinel teria posto no topo da fila." |
| 0:15–0:30 | Planilha aberta com o CSV. Destacar as colunas uma a uma: domínio do e-mail, nome da empresa, CNPJ (vazio na maioria), ganho/perdido. | "Um export do HubSpot: [N] leads dos últimos [M] meses. Domínio do e-mail, nome da empresa e uma coluna de ganho ou perdido. Essa coluna não entra na nota, só serve para conferir no fim." |
| 0:30–0:45 | Terminal. Digitar `[COMANDO DO BACKTEST] leads_antigos.csv`. Mostrar o progresso e cortar a espera. Na tela: "tempo real: [T] min". | "Um comando. Para cada linha, ele acha o CNPJ, consulta a Receita e compara com o perfil de cliente ideal desta empresa: [ICP EM UMA FRASE, ex.: indústrias de médio porte, ativas há mais de 5 anos]." |
| 0:45–1:15 | Ranking: posição, empresa, score, faixa, motivo. Zoom em três linhas: um HOT no topo, um COLD por MEI, um COLD por situação cadastral. | "Aqui está o ranking. No topo, score [S1], HOT. O motivo está em português: [LER O MOTIVO REAL DA SAÍDA, ex.: 'indústria de [setor], ativa há [N] anos, porte compatível com o perfil']. Mais para baixo, este é MEI: [LER O MOTIVO]. E este aqui está baixado na Receita: [LER O MOTIVO]. O vendedor teria pulado os dois sem abrir o site." |
| 1:15–1:30 | Última linha da saída, destacada: "[X] dos [Y] negócios ganhos seriam HOT". | "E a linha que importa: [X] dos [Y] negócios ganhos teriam caído em HOT. Ou seja, eram os leads que o time teria atacado primeiro." |
| 1:30–1:45 | Voltar ao ranking e destacar a coluna fonte do CNPJ. Mostrar exemplos de cada fonte e uma linha em branco. | "Esta coluna mostra de onde veio cada CNPJ: e-mail cadastrado na Receita igual ao domínio, rodapé do site ou formulário. Sem prova suficiente, fica em branco. CNPJ de agência ou de gateway de pagamento é descartado." |
| 1:45–2:00 | Tela final com nome, contato e o texto "CSV de leads antigos + 20 minutos". | "Quer ver isso com os seus leads? Exporta um CSV dos leads antigos com ganho/perdido e marca 20 minutos comigo. O link está [NA DESCRIÇÃO / NO COMENTÁRIO]. Os 10 primeiros clientes pagam metade no primeiro ano." |

## Notas

- Ritmo: cerca de 2,5 palavras por segundo. As falas acima cabem nas faixas de tempo se lidas sem pressa; os trechos entre colchetes devem ter no máximo 10 a 12 palavras.
- Se a saída mostrar quantos HOT eram negócios perdidos, vale citar em uma frase na faixa 1:15–1:30. Mostrar só o acerto e esconder o erro enfraquece a prova. [A CONFIRMAR: se o CLI mostra esse número]
- Não inventar números para o vídeo. Gravar só depois de um backtest real.
- Texto da tela final e da descrição: [SEU NOME] · [E-MAIL] · [LINK DA AGENDA].
