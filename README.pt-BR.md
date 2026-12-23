<p align="center"><img src="docs/icon.png" width="96" alt="EasyRGB"></p>

<h1 align="center">EasyRGB</h1>

<p align="center"><b>Todo o RGB do seu PC em um app leve. Instale, escolha as cores e pronto.</b></p>

<p align="center">
  Controlador de <b>RGB para Windows</b>, gratuito e de código aberto, feito sobre o <a href="https://openrgb.org">OpenRGB</a>.<br>
  Placa-mãe, memória, teclado e outros itens RGB num lugar só. Uma alternativa leve a<br>
  ASRock Polychrome, ASUS Aura Sync / Armoury Crate, MSI Mystic Light e Gigabyte RGB Fusion.
</p>

<p align="center">
  <a href="../../releases/latest/download/EasyRGB-Setup.exe"><b>Baixar EasyRGB-Setup.exe</b></a> &nbsp;·&nbsp; <a href="README.md">English</a>
</p>

<p align="center">
  <img src="docs/screenshot.png" alt="EasyRGB: a prévia das suas luzes, a paleta, os efeitos e os presets" width="920">
</p>

<p align="center">
  <img src="docs/demo.gif" alt="Clicar em presets e efeitos no EasyRGB muda as luzes na hora" width="720">
</p>

<p align="center">
  <img src="docs/devices.png" alt="Aba Aparelhos: cada peça do PC com suas cores, zonas e efeito próprio" width="49%">
  <img src="docs/automation.png" alt="Aba Automação: cores para cada jogo, modo noite e horários" width="49%">
</p>

> O app e a página do celular já vêm em português. Ele segue o idioma do Windows, ou você escolhe na aba **Ajustes**.

## Instalar

1. **[Baixe o EasyRGB-Setup.exe](../../releases/latest/download/EasyRGB-Setup.exe)** e execute.
2. Aceite uma vez o aviso de administrador do Windows (ele instala o OpenRGB e o driver de RGB).
3. O EasyRGB abre numa janela própria e mostra as peças RGB que encontrou. Escolha suas cores.

Não precisa de Python nem de downloads extras: o OpenRGB e o driver vêm dentro do instalador. Ele instala só para o seu
usuário, cria atalhos no menu Iniciar e na área de trabalho, restaura suas cores quando o PC liga e **se atualiza** com um clique.
Para remover: *Configurações → Aplicativos → EasyRGB*.

> [!TIP]
> O instalador ainda não tem assinatura de código, então o SmartScreen do Windows pode mostrar *"O Windows protegeu o computador"*.
> Clique em **Mais informações → Executar assim mesmo**. Todos os arquivos são gerados à vista de todos pelo [GitHub Actions](../../actions), a partir deste código.

Prefere sem instalador? Baixe o **EasyRGB-windows.zip** em [Releases](../../releases/latest), extraia e abra o `EasyRGB.exe`.

## O que você tem

| | |
|---|---|
| **Computador e periféricos** | **Computador** (placa-mãe, memória, fitas, coolers) e um cartão por **periférico** (ex.: *Teclado – Logitech G PRO*). Cada peça pode ter o seu efeito, e cada periférico também o seu brilho e a sua velocidade. |
| **Efeitos** | **Onda de cores** com a sua paleta, Respirar, Ciclo de cores, Arco-íris, Fluir e Música. A música segue o grave do que o PC toca, em quatro estilos, e nunca usa o microfone. Teclados também têm **Reação às teclas**, **Estrelas** e **Cor da tela**, usando a posição real de cada tecla. Mais os efeitos que vêm em cada chip. |
| **Prévia ao vivo** | O PC muda enquanto você escolhe a cor. Depois é só **Aplicar** ou **Descartar**. Ctrl+Z desfaz a última mudança. |
| **Cores por zona e por tecla** | Dê uma cor própria a qualquer zona ou grupo de teclas (WASD, setas, F1-F12...). Pentes de memória separados, espelhados ou contínuos. Nas saídas ARGB, digite quantas luzes a sua fita tem. |
| **Convive com os apps das marcas** | Deixe o Logitech G HUB aberto: o EasyRGB pinta o teclado direto por USB e retoma as luzes quando o G HUB as zera. **Beta:** Razer Synapse, Corsair iCUE e SteelSeries GG. |
| **Modo jogo** | **Adicionar jogo** mostra os programas abertos e os jogos instalados da Steam, Epic, GOG, Ubisoft, Xbox, EA, Riot e Battle.net. Cada jogo fica com um preset ou com as cores da capa dele na Steam, e com o seu próprio efeito. Ao fechar o jogo, o seu visual volta. |
| **Pegar cores de…** | Uma imagem que você escolhe, arrasta ou cola, o seu papel de parede atual (Wallpaper Engine ou Windows) ou qualquer ponto da tela. De uma imagem saem de 3 a 6 cores vivas, sólidas ou naturais, com prévia antes de aplicar. |
| **Luzes apagadas quando o PC dorme** | As luzes apagam quando você bloqueia a tela, o PC suspende ou o monitor desliga, e voltam depois. Vem ligado em Automação e funciona com o EasyRGB aberto. |
| **Controle pelo celular** | Leia um QR code e seu Android ou iPhone controla luzes, paleta, presets, efeitos, brilho e velocidade, e pega cores de uma foto. Sem app para instalar. Vem desligado e só funciona na rede de casa. |
| **Horários e atalhos** | O modo noite escurece à noite e restaura de manhã. Atalhos globais que você mesmo escolhe. |
| **Presets e compartilhamento** | 13 presets prontos (GTA VI, Cyberpunk 2077, Valorant, Vaporwave...) e os seus, que guardam também o efeito, a velocidade e o brilho. Compartilhe visuais com códigos `EASYRGB1-...` e na [galeria da comunidade](GALLERY.md). |
| **Paleta e mapa do teclado** | Combinações de cores, sortear e arrastar para reordenar. O cartão do teclado desenha cada tecla na sua cor, e um clique numa tecla dá uma cor só para ela. |
| **Visuais recentes** | Volte a qualquer um dos seus últimos visuais em **Recentes**, ao lado dos presets, ou pelo ícone da bandeja. |
| **Backup e desfazer** | Exporte suas configurações para um arquivo e importe em outro PC. **Desfazer tudo...** (com duas confirmações) deixa o PC como era antes. |
| **Leve, pode ficar ligado** | Cerca de 50 MB em segundo plano e quase 0% de CPU com cores fixas. Fica na bandeja, perto do relógio, então não precisa fechar: fechar a janela mantém o app rodando, e só use Sair do EasyRGB no menu da bandeja se quiser parar. Efeitos animados, modo jogo e horários funcionam só enquanto ele roda. As partes pesadas (música, cores de imagem) só rodam enquanto você as usa. |
| **Seu idioma** | Inglês, português, espanhol, francês e chinês simplificado já vêm no app, que segue o Windows ou o idioma que você escolher na aba **Ajustes**. Qualquer outro idioma pode ser traduzido por uma IA (*Ajustes → Traduzir com IA*). Instalador em 30 idiomas. |

### Controle pelo celular

<p align="center"><img src="docs/phone.png" width="280" alt="A página do EasyRGB num iPhone: paleta, presets e o botão de desfazer"></p>

Clique no ícone de celular no topo do app, ligue e aponte a câmera para o QR code. Depois use **Adicionar à tela inicial** do navegador. No iPhone o ícone abre em tela cheia. No Android ele abre no Chrome com a barra de endereço, porque o Chrome só instala páginas servidas por HTTPS.

Só funciona com o celular no mesmo Wi-Fi do PC, e o Windows precisa tratar essa rede como privada. A conexão dentro da sua rede não é criptografada. O QR code leva uma chave secreta, então não compartilhe print dele. **Desconectar celulares** cria uma chave nova. O celular só consegue mudar luzes e presets, mais nada.

## Extras com IA (opcional)

Você nunca precisa de IA para usar o EasyRGB, mas ela agiliza algumas coisas.

**Mude suas luzes conversando.** No EasyRGB abra *Ajustes → Conectar a uma IA* e clique em **Conectar** ao lado da sua IA. Um clique funciona para **Claude Desktop, Claude Code, Cursor, GitHub Copilot (VS Code), Windsurf, Gemini CLI, Codex e LM Studio**. Depois é só pedir: *"deixa tudo roxo"*, *"onda no teclado com as cores do GTA VI"*, *"brilho em 30%"*, *"apaga as luzes"*. Usa outro app com MCP? *Outra IA (configuração para copiar)* mostra as configurações para copiar (comando `EasyRGB.exe`, argumento `--mcp`).

**Peça cores a uma IA.** Clique em **Pegar cores de… → Uma IA neste PC**. Ele copia um pedido pronto que diz à IA onde o EasyRGB está e como conectar. Cole numa IA que rode no seu PC, descreva um clima e ela aplica o visual. Um chat no navegador não alcança as suas luzes: escolha **Um chat no navegador**, e ele te devolve cores para colar na paleta.

<details>
<summary><b>Servidor MCP: as ferramentas e a configuração para qualquer app</b></summary>

O EasyRGB vem com um servidor MCP local (stdio). Não precisa de conta nem de chave de API, e só conversa com o EasyRGB do seu PC.

| Ferramenta | O que faz |
|---|---|
| `easyrgb_get_status` | Lê o visual, os aparelhos com suas zonas e os presets |
| `easyrgb_apply_look` | Aplica cores ou um preset, com efeito, velocidade, direção e brilho |
| `easyrgb_set_device` | Muda um aparelho ou uma zona (só o teclado, só a memória) |
| `easyrgb_set_brightness` | Muda o brilho de todas as luzes |
| `easyrgb_switch_lights` | Apaga as luzes ou acende de novo com o mesmo visual |
| `easyrgb_save_preset` | Salva o visual de agora, ou uma paleta, como preset |

```json
{
  "mcpServers": {
    "easyrgb": {
      "command": "C:\\Users\\VOCE\\AppData\\Local\\Programs\\EasyRGB\\EasyRGB.exe",
      "args": ["--mcp"]
    }
  }
}
```

*Ajustes → Conectar a uma IA → Outra IA* mostra isso já com a pasta certa.
</details>

<details>
<summary><b>Deixe uma IA configurar tudo a partir do código</b></summary>

O EasyRGB também é um **modelo quase pronto**: um agente de IA lê o [`AGENTS.md`](AGENTS.md), instala tudo, detecta seu hardware e configura para o *seu* PC, perguntando só quais cores você gosta.

1. Baixe este repositório (**Code → Download ZIP**) e extraia, por exemplo em `C:\EasyRGB`.
2. Abra um agente de IA que execute comandos (Claude Code, Codex, Gemini CLI, Cursor...) **nessa pasta** e cole o texto de [`START-HERE.txt`](START-HERE.txt), que tem versão em português.
</details>

<details>
<summary><b>Rodar do código, comandos e testes</b></summary>

**Requisitos:** Windows 10/11, hardware [suportado pelo OpenRGB](https://openrgb.org/devices.html) e [Python 3.11 ou mais novo](https://www.python.org/downloads/). Execute o `EasyRGB.bat`: na primeira vez ele instala o OpenRGB 1.1 oficial, as bibliotecas Python (por versão do Python) e o driver PawnIO. Se o ASRock Polychrome abre com o Windows, ele pergunta antes de desligar isso (nada é apagado). Para desfazer, use o `Voltar para ASRock (admin).ps1`.

```bash
cd app
python rgb_controller.py detectar            # relatório do PC (JSON) para a IA
python rgb_controller.py listar              # aparelhos, zonas e efeitos dos chips
python rgb_controller.py backup / restaurar  # salva ou restaura todas as configurações
python rgb_controller.py autoteste           # confere bibliotecas, áudio, captura de tela e recursos
python mcp_server.py                         # servidor MCP por stdio
cd ..
python -m unittest discover -s tests -v      # sem precisar de hardware
python tools/build_exe.py                    # gera EasyRGB.exe, zip e EasyRGB-Setup.exe
```

Os mesmos comandos funcionam como `EasyRGB.exe <comando>` no app instalado.
</details>

## Ajude a testar seu hardware

O EasyRGB é totalmente testado em placas-mãe ASRock, memórias Kingston FURY e teclados Logitech G. Razer, Corsair e SteelSeries funcionam pelos apps próprios (beta), e o OpenRGB suporta centenas de outros aparelhos: ASUS Aura, MSI Mystic Light, Gigabyte RGB Fusion, HyperX, NZXT, Cooler Master, Thermaltake, Lian Li, Roccat, Redragon e mais.

Se você tem algum deles, um teste de 2 minutos ajuda todo mundo:
1. Instale o EasyRGB e escolha uma cor e um efeito para cada aparelho.
2. Abra um [relatório de teste de hardware](../../issues/new?template=hardware-test.yml) e conte o que funcionou.

Algo quebrou? No EasyRGB abra a aba **Ajustes** e clique em **Reportar**. Ele copia um resumo do seu PC e dos aparelhos (sem nome de usuário e sem pastas) e abre o formulário acima. Cole lá. O EasyRGB não envia nada sozinho.

Quer ajudar de outras formas? Veja o [CONTRIBUTING.md](CONTRIBUTING.md).

## Licença

Copyright (C) 2026 lucianookdp

O EasyRGB é software livre sob a [GNU General Public License](LICENSE), versão 3 ou (à sua escolha) qualquer versão posterior. Você pode usar, estudar, alterar e compartilhar. Se distribuir uma versão alterada, ela continua sob a GPL e precisa vir com o código-fonte. Não há garantia.

**Mantenha o crédito, por favor.** Se compartilhar o EasyRGB ou algo baseado nele, a licença pede que você mantenha o arquivo `NOTICE` e as linhas de copyright, e mostre isto no seu README ou no app: *Baseado no EasyRGB, de [lucianookdp](https://github.com/lucianookdp/EasyRGB)*. Os termos exatos estão no [`NOTICE`](NOTICE).

As versões até a 1.2.5 saíram sob a licença MIT e continuam com ela. O OpenRGB, o driver PawnIO e as bibliotecas Python do download mantêm as próprias licenças, listadas em `THIRD-PARTY-NOTICES.txt` na pasta do EasyRGB.

---

<p align="center">Se o EasyRGB é útil para você, uma estrela no GitHub ajuda outras pessoas a encontrá-lo. Sem pressão: é um pedido, não uma obrigação.</p>

<p align="center"><sub>Feito sobre <a href="https://openrgb.org">OpenRGB</a>, <a href="https://github.com/namazso/PawnIO.Setup">PawnIO</a> e <a href="https://github.com/jath03/openrgb-python">openrgb-python</a>. Use por sua conta e risco. GPL-3.0-or-later.</sub></p>
