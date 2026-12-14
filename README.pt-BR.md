# Shinobi NEXUS Translator

[English](README.md) · **Português (Brasil)**

Jogue Shinobi NEXUS com os textos em japonês traduzidos, no PC e no Android:

- **PC (versão da DMM):** um app para Windows que traduz dentro da própria interface do jogo
  enquanto você joga, com uma tradução pronta, um modelo de IA local ou um serviço na nuvem. Veja
  [Instalação no PC](#instalação-no-pc-dmm).
- **Android (versão do Google Play):** um app que traduz o jogo no seu celular, sem root: a
  história, os menus, as missões, os itens, as habilidades e os nomes. Veja
  [App para Android](#app-para-android-google-play).

Os dois usam as mesmas traduções prontas (inglês e português do Brasil) e os mesmos
[arquivos de tradução](#arquivos-de-tradução).

> Ferramenta não oficial feita por fãs, sem ligação com o jogo, sua publicadora ou a DMM. Veja
> [Segurança](#segurança).

Os apps são em inglês: os nomes de botões e opções aparecem aqui como estão neles.

## Instalação no PC (DMM)

1. **Prepare a DMM.** Siga os passos
   [deste guia](https://gist.github.com/tilda/d52a8c7fa3f161de6cc45bbd2a1cbeec) e depois instale o
   Shinobi NEXUS pelo DMM Game Player.
   > Para usar o **Fast launch**, adicione também `ShinobiNexusTranslator` e o `ShinoviNexus.exe` do
   > jogo em *Tunneled applications*.
2. **Instale o app.** Baixe `ShinobiNexusTranslator-Setup-<versão>.exe` em
   [Releases](https://github.com/Newangel105/ShinobiNexusTL/releases/latest) e execute.
   - Você escolhe a pasta de instalação e se quer um atalho na área de trabalho.
   - Ele aparece no **Iniciar** e em **Aplicativos instalados**, onde dá para desinstalar.
   - **SmartScreen:** o instalador não é assinado, então o Windows pode exibir um aviso. Clique em
     **Mais informações → Executar assim mesmo**.
3. **Escolha o mecanismo de tradução:**
   - **Local model** (modelo local): clique em **Download** em um modelo. O Gemma 4 E4B é o
     recomendado.
   - **Cloud provider** (serviço na nuvem): informe uma chave ou faça login.
   - **Dictionary only** (só o dicionário).
4. **Escolha como o jogo abre (em Game):**
   - **Fast launch:** usa o seu login da DMM sem abrir o DMM Game Player.
   - **DMM Game Player:** o jeito normal.
   - **Custom launch:** abre o `ShinoviNexus.exe` do jogo diretamente, sem o DMM Game Player, com os
     parâmetros que você digitar. O jogo precisa aceitar esses parâmetros.
5. **Escolha o idioma (em Language).** Se quiser, clique em **Download** ao lado da tradução pronta
   (inglês ou português do Brasil). Ela cobre a história, as falas da tela inicial, as escolhas e os
   menus, que já aparecem traduzidos desde o começo. Quando sair uma versão melhor, aparece ali um
   botão **Update**. Veja [Arquivos de tradução](#arquivos-de-tradução).
6. **Clique em ▶ Play.** O app fica na bandeja do sistema e fecha junto com o jogo. Para sair a
   qualquer momento, clique com o botão direito no ícone da bandeja e escolha **Quit**.

## App para Android (Google Play)

Para a versão do Google Play do Shinobi NEXUS, no Android 12L ou mais novo. O app traduz os textos
nos arquivos do jogo no seu celular: a história, as escolhas, as falas da tela inicial, os menus e
avisos, e os dados do jogo (missões, itens, habilidades e habilidades de líder, nomes de personagens
e cartas, inimigos, fases, trajes). Não precisa de root: ele funciona pelo
[Shizuku](https://shizuku.rikka.app/), que deixa um app fazer o que uma conexão de depuração com o
PC faria.

1. **Instale o Shizuku** ([GitHub](https://github.com/RikkaApps/Shizuku/releases) ou Google Play) e
   inicie-o pela **Depuração sem fio**, como o Shizuku explica. Depois que o celular reiniciar, é
   preciso iniciá-lo de novo.
2. **Instale o app.** Baixe `ShinobiNexusTranslator-Android-<versão>.apk` da release *Android app*
   mais nova na página [Releases](https://github.com/Newangel105/ShinobiNexusTL/releases) e abra o
   arquivo (permita instalar apps pelo navegador ou pelo app de arquivos quando ele pedir). As
   versões novas aparecem no próprio app (**Update the app**).
3. **Baixe os dados do jogo.** No jogo: tela de título › メニュー › 一括ダウンロード (baixar tudo).
4. **Traduza.** Abra o **Shinobi NEXUS Translator**, permita o acesso no Shizuku, escolha o idioma e
   toque em **Translate the game**. O jogo precisa estar fechado enquanto os arquivos mudam: o app
   pergunta e fecha o jogo.
5. **Toque em Play.**

- **Restore Japanese** devolve os arquivos originais do jogo. Se faltar algum, o jogo baixa de novo
  (um download pequeno na tela de título).
- **Quando a Play Store atualizar o jogo,** abra o tradutor antes de jogar: ele ajusta a tradução à
  nova versão (com o Shizuku rodando ele faz isso sozinho em segundo plano; senão, avisa você). Depois
  de uma atualização com história ou eventos novos, toque em **Translate the game** de novo: os
  arquivos novos ficam em japonês até lá.
- **Texto em imagens:** ligue em **Text in pictures** (o leitor de texto é baixado uma vez, 46 MB) e
  permita o compartilhamento de tela quando o Android pedir. Botões e frases desenhados como imagem
  ganham a tradução por cima. A tela é lida só no celular.
- **As suas correções:** **Import file** recebe um arquivo de tradução (seu, de um amigo ou feito na
  [oficina](#oficina-de-tradução) do app do PC); as linhas dele valem mais que as baixadas.
  **Export text** salva as linhas ainda em japonês, ou todos os textos do jogo com as traduções, para
  traduzir ou corrigir e importar o resultado.
- **Ainda em japonês:** texto desenhado em imagens (a não ser com Text in pictures ligado), as
  páginas de notícias, os títulos dos presentes na caixa de presentes (vêm do servidor do jogo) e as
  linhas que faltam na tradução pronta.
- **Versões de teste** são assinadas com uma chave de desenvolvimento: uma versão futura com a chave
  definitiva pode exigir desinstalar e instalar de novo uma vez.

## Mecanismos de tradução (PC)

| Mecanismo | Custo | Observações |
|---|---|---|
| Modelo local | Grátis | Roda na sua placa de vídeo (NVIDIA, AMD ou Intel, via Vulkan), ou no processador se nenhuma placa funcionar; funciona offline. Os modelos têm de 0,6 a 5 GB, são baixados uma vez só e conferidos com um SHA-256 publicado |
| Claude, OpenAI, Gemini, DeepSeek | Cobrado por requisição na sua conta | Chave de API, guardada no Gerenciador de Credenciais do Windows |
| Plano do ChatGPT | Os limites do seu plano | Login com o ChatGPT no navegador |
| Ollama | Grátis | Neste PC ou em outro computador |
| Só o dicionário | Grátis | Traduz apenas o que já está no dicionário |

- **O que vai para a nuvem:** só o texto que ainda não está no dicionário, e cada texto uma vez só.
  Cada sessão para de enviar ao chegar a 1.000 requisições (dá para mudar isso).
- **Claude:** o Opus 5.5 e o Sonnet 5.5 usam o fallback do lado do servidor da Anthropic (beta).

## Bom saber (PC)

- **Dados:** as configurações, o dicionário, os modelos e as traduções baixadas ficam em
  `%LOCALAPPDATA%\ShinobiNexusTL`; as imagens em inglês ficam na pasta `pictures` dentro da pasta de
  instalação. Ao desinstalar, o app pergunta se você quer apagá-los.
- **Verificação de atualização:** quando a janela abre, o app pergunta ao GitHub quais traduções
  prontas existem. Nada é baixado até você clicar. Com as [imagens em inglês](#imagens-em-inglês-pc)
  ligadas, ele também baixa sozinho um conjunto de imagens mais novo.
- **Dicionário:** vai sendo preenchido enquanto você joga. Cada texto é traduzido uma vez e depois
  aparece na hora.
- **Idiomas:** inglês, francês, alemão, espanhol, português (Brasil/Portugal), italiano, holandês,
  indonésio, russo e chinês tradicional. São os que a fonte do jogo consegue exibir.
- **Textos longos** quebram a linha ou diminuem um pouco para caber no espaço. Falas que aparecem
  letra por letra mostram a tradução inteira.
- **O Fast launch volta para o DMM Game Player** quando não consegue abrir o jogo direto (há uma
  atualização pendente, o login expirou ou o app não está no túnel da VPN).
- **As páginas de notícias e de taxas do gacha** são traduzidas dentro do próprio navegador do jogo
  antes de aparecer, mantendo o layout e os links.
- **Texto em imagens** (botões desenhados como imagem, frases em imagens de ajuda e descrições do
  gacha) é lido no seu PC, e a tradução aparece por cima, na cor do próprio botão. A arte dos
  banners, os logotipos e os rótulos das telas de personagem ficam como estão, e nada é lido
  enquanto as notícias estão abertas. Ligue ou desligue em **Text in pictures**; o leitor de texto
  (46 MB) é baixado na primeira vez que você joga. Para escondê-lo por um momento: ícone da
  bandeja → **Show translations of pictures**. Fica desligado enquanto as
  [imagens em inglês](#imagens-em-inglês-pc) estão ligadas.
- **Janela redimensionável e tela cheia:** em **Game**, marque *Let me resize and maximize the game
  window*. Aí dá para arrastar a borda (a janela mantém o formato do jogo), maximizar como qualquer
  janela ou apertar **F11** para tela cheia sem bordas, que continua na tela quando você dá Alt+Tab
  (F11 de novo volta para a janela). O jogo é redesenhado no novo tamanho.
- **Não é traduzido:** a voz.

## Imagens em inglês (PC)

Os botões, abas e selos dos menus têm o japonês desenhado na própria imagem. Em **English pictures**,
marque *Replace pictures and buttons with English versions*: o app baixa versões em inglês deles da
release [English pictures](https://github.com/Newangel105/ShinobiNexusTL-pictures/releases/tag/pictures)
(conferidas com um SHA-256 publicado), e o jogo mostra essas no lugar das dele. A troca é feita na
memória enquanto você joga; os arquivos do jogo não mudam. Por enquanto, só em inglês.

- **Texto em imagens** fica desligado enquanto as imagens em inglês estão ligadas (ele leria os
  mesmos botões). Ele volta como estava quando você as desliga.
- **Suas próprias imagens:** a pasta `pictures\en` dentro da pasta de instalação (**Open pictures
  folder** no app). Um PNG ali substitui a imagem do jogo com o mesmo nome e tamanho. **Add a
  picture…** coloca uma lá para você: confere o tamanho com a imagem que já está na pasta e guarda
  essa como `<nome>.png.bak`. Uma imagem com o nome certo mas o tamanho errado não é usada, e o log
  avisa.
- **Atualizações** nunca sobrescrevem uma imagem que você adicionou ou mudou.
- **Os cards de evento** mantêm o nome de um evento para o outro. Um card em inglês só aparece
  enquanto o jogo ainda tem o card a partir do qual ele foi feito; assim, o card de um evento novo
  fica em japonês até a versão em inglês dele ser publicada.

## Arquivos de tradução

Um arquivo de tradução é texto simples, uma linha por texto: `japonês=tradução`. Sequências
especiais: `\n` é uma quebra de linha e `\=` é um sinal de igual. Linhas que começam com `//` são
comentários; `// language: pt-BR` define o idioma (se faltar, ele vem do nome do arquivo, por
exemplo `historia-pt-BR.txt`, ou é inglês). Os arquivos prontos seguem a ordem de leitura, agrupados
sob títulos como `// == História principal · Prólogo, Episódio 1: Assalto ==` (episódios da história,
histórias de personagem, falas da tela inicial, nomes, menus, textos da interface, dados do jogo); os
títulos também são comentários.

- **Prontos:** os dois apps baixam esses arquivos da release
  [Ready-made translations](https://github.com/Newangel105/ShinobiNexusTL/releases/tag/translations)
  e conferem cada um com um SHA-256 publicado. No PC: **Language → Download**, guardados na pasta de
  dados. No Android: para o idioma escolhido, quando você traduz o jogo, com **Update translation**
  quando sai uma versão mais nova.
- **No Android:** **Import file** adiciona um arquivo seu; as linhas dele valem mais que as prontas.
- **Seus próprios arquivos (PC):** a pasta `translations` dentro da pasta de instalação (**Open
  translations folder** no app). Todo arquivo ali é usado para o idioma dele.
- **O que vale mais:** as linhas que você escreveu ou conferiu na oficina, depois seus próprios
  arquivos, depois os termos exatos do glossário (nomes, rótulos de atributos), depois a tradução
  pronta, depois as traduções do próprio app. O que não estiver em nenhum deles é traduzido pelo seu
  mecanismo.
- **Vários arquivos seus:** são combinados em ordem alfabética do nome; quando dois têm a mesma linha,
  vale o que vem depois.
- **Compartilhar:** **Export my translations…** salva tudo o que você tem (arquivos e o seu dicionário)
  em um único arquivo que qualquer pessoa pode importar. Para usar uma tradução melhor, é só trocar o
  arquivo.

## Oficina de tradução

**Language → Translation workshop…** mostra todos os textos conhecidos do jogo numa única tabela: o
japonês, a tradução que o jogo mostra, se ela falta, se é da máquina ou conferida por uma pessoa, e de
onde vem. As linhas ficam na ordem de leitura (**Reading order**, ou **Problems first** para os
problemas primeiro), e a lista de **seções** escolhe um episódio da história, as falas de uma
personagem na tela inicial, um menu ou um tipo de dado do jogo.

- **Corrigir uma linha:** clique duas vezes na tradução, ou selecione a linha e edite embaixo. A sua
  linha fica *conferida*: o modelo nunca a substitui, e ela vale mais que qualquer arquivo. O app não
  aceita uma edição sem um marcador como `{0}` (o jogo coloca ali um número ou um nome).
- **O modelo:** **Translate missing lines** e **Re-translate** usam só o modelo local (nada é enviado,
  sem custo). Uma linha retraduzida substitui a linha do arquivo até uma tradução pronta mais nova
  mudar essa linha.
- **Aba Glossary:** quantas linhas usam cada termo, quantas ainda não usam a forma dele (⚠ na
  tabela), e **Re-translate its machine lines** depois de mudar um termo.
- **Trazer:** **Scan the game (DMM)** lê os textos dos arquivos do jogo (só leitura, cerca de um
  minuto); **Import a translation file…** recebe as correções de um amigo ou a exportação do app do
  celular; **Get the phone's game text (adb)** lê os textos do app do celular por USB ou depuração sem
  fio.
- **Enviar:** as mudanças chegam ao jogo no PC na hora, se ele estiver aberto (na próxima vez que ele
  mostrar aquele texto), ou a partir do próximo Play. **Send to the phone (adb)** / **Export for the
  phone…** passam ao app do celular o que este PC sabe além da tradução pronta; **Export my
  corrections…** salva só as linhas conferidas por uma pessoa, para mandar a quem faz a tradução
  pronta.

## Segurança

- **PC: nenhum arquivo do jogo é alterado.** O tradutor roda dentro do jogo, na memória, só enquanto
  você joga.
- **Android: os arquivos do jogo no seu celular são alterados.** O app reescreve os textos nos
  arquivos baixados e nos dados do jogo (pelo Shizuku, sem root) e guarda o necessário para desfazer
  isso: **Restore Japanese** devolve os originais. O app não contém nenhum arquivo do jogo; ele lê o
  que precisa do jogo instalado no seu celular.
- **Páginas de notícias (PC):** para traduzi-las, o app liga a porta de depuração do navegador embutido do
  jogo enquanto ele está aberto (só em `127.0.0.1`, então apenas programas no seu PC conseguem
  acessá-la).
- **Texto em imagens:** a imagem do jogo é lida no seu PC ou celular e não é enviada para lugar
  nenhum. Só o texto em japonês encontrado nela vai para o seu mecanismo, como qualquer outro texto.
- **Ele não se esconde** de nenhuma proteção.
- **Termos de serviço:** os termos do jogo (art. 13) proíbem ferramentas de terceiros, modificação do
  cliente e uso fora do Japão. Isso vale para os dois apps. O risco para a sua conta é você quem
  avalia.

## Solução de problemas

| Problema | Solução |
|---|---|
| "could not attach to the game" | Execute o app como administrador |
| "self-test failed" (modelo local) | Tente outro modelo ou atualize o driver da placa de vídeo |
| A tradução de uma imagem cobre algo que não deveria | Ícone da bandeja → **Show translations of pictures**, ou desligue **Text in pictures** |
| Um botão continua em japonês com as imagens em inglês ligadas | Só as imagens do conjunto publicado mudam. O card de um evento novo fica em japonês até a versão em inglês sair. Se preferir, desligue-as e use **Text in pictures** |
| A sua própria imagem não é usada | O log no app avisa quando o nome bate mas o tamanho não |
| Qualquer outra coisa (PC) | Veja `data\logs\launcher.log` na pasta de dados |
| Android: o app pede o Shizuku | Inicie o Shizuku de novo (é preciso depois de cada reinício do celular) |
| Android: tela preta ou menus em japonês depois que o jogo atualizou | Abra o tradutor com o Shizuku rodando: ele ajusta a tradução. **Restore Japanese** também resolve |

## A partir do código-fonte

```powershell
py -3.12 -m venv .venv; .venv\Scripts\python.exe -m pip install -r service\requirements.lock.txt
.venv\Scripts\pythonw.exe ShinobiNexusTL.pyw                 # executar
powershell -ExecutionPolicy Bypass -File build\build.ps1     # gerar o instalador (precisa do Inno Setup)
```

## Créditos

- [DanteTL](https://github.com/nhmelo/danteTL) (Apache-2.0): estilo da interface, lista de modelos,
  serviços na nuvem e a sobreposição para texto em imagens.
- [MeikiOCR](https://github.com/rtr46/meikiocr) (Apache-2.0): leitura de japonês em imagens.
- [DMMGamePlayerFastLauncher](https://github.com/fa0311/DMMGamePlayerFastLauncher) (MIT): a abertura
  silenciosa pela DMM.
- [Shizuku](https://github.com/RikkaApps/Shizuku) (Apache-2.0): o jeito de o app para Android mudar
  os arquivos do jogo sem root.
- [UnityPy](https://github.com/K0lb3/UnityPy) (MIT): o app para Android lê e escreve os arquivos do
  jogo com uma adaptação dele.

Veja `THIRD_PARTY_NOTICES.md`.
