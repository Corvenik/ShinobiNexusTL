# Shinobi NEXUS Translator

[English](README.md) · **Português (Brasil)**

Jogue Shinobi NEXUS (DMM, PC) com os textos em japonês traduzidos dentro da própria interface do jogo.

> Ferramenta não oficial feita por fãs, sem ligação com o jogo, sua publicadora ou a DMM. Veja
> [Segurança](#segurança).

O app é em inglês: os nomes de botões e opções aparecem aqui como estão nele.

## Instalação

1. **Prepare a DMM.** Siga os passos
   [deste guia](https://gist.github.com/tilda/d52a8c7fa3f161de6cc45bbd2a1cbeec) e depois instale o
   Shinobi NEXUS pelo DMM Game Player.
   > Para usar o **Fast launch**, adicione também `ShinobiNexusTranslator` em *Tunneled applications*.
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
5. **Escolha o idioma (em Language).** Se quiser, clique em **Download** ao lado da tradução pronta
   (inglês ou português do Brasil). Ela cobre a história, as falas da tela inicial, as escolhas e os
   menus, que já aparecem traduzidos desde o começo. Quando sair uma versão melhor, aparece ali um
   botão **Update**. Veja [Arquivos de tradução](#arquivos-de-tradução).
6. **Clique em ▶ Play.** O app fica na bandeja do sistema e fecha junto com o jogo. Para sair a
   qualquer momento, clique com o botão direito no ícone da bandeja e escolha **Quit**.

## Mecanismos de tradução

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

## Bom saber

- **Dados:** as configurações, o dicionário, os modelos e as traduções baixadas ficam em
  `%LOCALAPPDATA%\ShinobiNexusTL`. Ao desinstalar, o app pergunta se você quer apagá-los.
- **Verificação de atualização:** quando a janela abre, o app pergunta ao GitHub quais traduções
  prontas existem. Nada é baixado até você clicar.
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
  bandeja → **Show translations of pictures**.
- **Janela redimensionável e tela cheia:** em **Game**, marque *Let me resize and maximize the game
  window*. Aí dá para arrastar a borda (a janela mantém o formato do jogo), maximizar como qualquer
  janela ou apertar **F11** para tela cheia sem bordas, que continua na tela quando você dá Alt+Tab
  (F11 de novo volta para a janela). O jogo é redesenhado no novo tamanho.
- **Não é traduzido:** a voz.

## Arquivos de tradução

Um arquivo de tradução é texto simples, uma linha por texto: `japonês=tradução`. Sequências
especiais: `\n` é uma quebra de linha e `\=` é um sinal de igual. Linhas que começam com `//` são
comentários; `// language: pt-BR` define o idioma (se faltar, ele vem do nome do arquivo, por
exemplo `historia-pt-BR.txt`, ou é inglês). Os arquivos prontos seguem a ordem de leitura, agrupados
sob títulos como `// == História principal · Prólogo, Episódio 1: Assalto ==` (episódios da história,
histórias de personagem, falas da tela inicial, nomes, menus, textos da interface, dados do jogo); os
títulos também são comentários.

- **Prontos:** o app baixa esses arquivos da release
  [Ready-made translations](https://github.com/Newangel105/ShinobiNexusTL/releases/tag/translations)
  (**Language → Download**), confere cada um com um SHA-256 publicado e guarda na pasta de dados.
- **Seus próprios arquivos:** a pasta `translations` dentro da pasta de instalação (**Open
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

- **Nenhum arquivo do jogo é alterado.** O tradutor roda dentro do jogo, na memória, só enquanto você
  joga.
- **Páginas de notícias:** para traduzi-las, o app liga a porta de depuração do navegador embutido do
  jogo enquanto ele está aberto (só em `127.0.0.1`, então apenas programas no seu PC conseguem
  acessá-la).
- **Texto em imagens:** a imagem da janela do jogo é lida no seu PC e não é enviada para lugar
  nenhum. Só o texto em japonês encontrado nela vai para o seu mecanismo, como qualquer outro texto.
- **Ele não se esconde** de nenhuma proteção.
- **Termos de serviço:** os termos do jogo (art. 13) proíbem ferramentas de terceiros, modificação do
  cliente e uso fora do Japão. O risco para a sua conta é você quem avalia.

## Solução de problemas

| Problema | Solução |
|---|---|
| "could not attach to the game" | Execute o app como administrador |
| "self-test failed" (modelo local) | Tente outro modelo ou atualize o driver da placa de vídeo |
| A tradução de uma imagem cobre algo que não deveria | Ícone da bandeja → **Show translations of pictures**, ou desligue **Text in pictures** |
| Qualquer outra coisa | Veja `data\logs\launcher.log` na pasta de dados |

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

Veja `THIRD_PARTY_NOTICES.md`.
