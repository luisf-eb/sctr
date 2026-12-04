# Guia Completo de Estudo e Defesa — Firmware do Módulo 6 (SCTR)

Este guia explica **como funciona e por que foi feita cada decisão** no firmware do **Módulo 6 (Dispositivo Atuador)**, implementado em [`../firmware/`](../firmware/). O objetivo é eliminar qualquer "caixa-preta" do código para que você consiga apresentar o trabalho com segurança e responder perguntas técnicas profundas sobre sistemas embarcados, tempo real, FreeRTOS, rede UDP/Wi-Fi, hardware e máquina de estados.

> **Referências principais:** [`../GLOSSARY.md`](../GLOSSARY.md) (vocabulário do domínio), [`../../relatorio/TR-06_Modulo6.tex`](../../relatorio/TR-06_Modulo6.tex) (especificação formal) e os arquivos de código em [`../firmware/`](../firmware/).

---

## Sumário

1. [Visão Geral e Mapa dos Arquivos](#1-visão-geral-e-mapa-dos-arquivos)
2. [Fundamentos de Microcontroladores, Memória e C/C++ usados aqui](#2-fundamentos-de-microcontroladores-memória-e-cc-usados-aqui)
3. [Hardware, Pinos e Proteção *Fail-Safe*](#3-hardware-pinos-e-proteção-fail-safe)
4. [Arquitetura de Tempo Real — FreeRTOS Dual-Core](#4-arquitetura-de-tempo-real--freertos-dual-core)
5. [Rede Wi-Fi, Protocolo UDP/JSON e BSD Sockets (lwIP)](#5-rede-wi-fi-protocolo-udpjson-e-bsd-sockets-lwip)
6. [Máquina de Estados Formal (`T01`–`T14`)](#6-máquina-de-estados-formal-t01t14)
7. [Instrumentação Temporal, WCET Empírico e RTA](#7-instrumentação-temporal-wcet-empírico-e-rta)
8. [Rastreamento Passo a Passo (do Boot ao Disparo de Proteção)](#8-rastreamento-passo-a-passo-do-boot-ao-disparo-de-proteção)
9. [Conexão entre Firmware e os Ensaios `T-01` a `T-10`](#9-conexão-entre-firmware-e-os-ensaios-t-01-a-t-10)
10. [Banco de Perguntas Difíceis da Banca e Respostas Prontas](#10-banco-de-perguntas-difíceis-da-banca-e-respostas-prontas)
11. [Roteiro Sugerido para Apresentação (10–20 min)](#11-roteiro-sugerido-para-apresentação-1020-min)

---

## 1. Visão Geral e Mapa dos Arquivos

### 1.1 Qual é a missão do Módulo 6?

Na subestação digital do projeto de SCTR, o Módulo 6 emula o **estágio de atuação de um disjuntor tripolar** (`CH-01`) vinculado à Unidade de Medição `MU-01`:

- **Recebe na porta UDP `5006`**:
  - **Disparos de Proteção (`TRIP` / `101/1`)** enviados pelo **Módulo 2** (proteção 50/51) — caminho ***hard real-time*** com prioridade absoluta.
  - **Manobras Manuais (`CMD_CHAVE` / `103/2`)** enviadas pelo **Módulo 3** (IHM) — caminho ***soft real-time*** subordinado às regras de segurança.
- **Aciona o hardware**: um relé eletromecânico de 5 V (`GPIO25`), LEDs de status e ponto de teste para osciloscópio (`GPIO26`), além de ler um botão físico de Reset Local (`GPIO32`).
- **Publica na porta UDP `5002` (broadcast)**:
  - **Estado da Chave (`EST_CHAVE` / `103/1`)** em duas situações: imediatamente como **Confirmação (ACK)** após comandos/transições, e periodicamente a cada **1.000 ms ± 20 ms** como **Batimento (*heartbeat*)**.
- **Orçamento de tempo real**:
  - Cadeia crítica ponta a ponta: $\text{Módulo 1} \rightarrow \text{Módulo 2} \rightarrow \text{Módulo 6} \le \mathbf{32\text{ ms}}$ (desprezando o tempo mecânico da armadura do relé).
  - Parcela do Módulo 6 + rede M2→M6: **$< 10\text{ ms}$**.
  - Parcela estritamente interna do firmware (`T_RX` → `T_ATUACAO` → `PIN_RELE`): **$\le 2\text{ ms}$** (determinística, comprovada por WCET + RTA).

### 1.2 Mapa de arquivos do firmware

Todo o firmware está organizado em apenas **3 arquivos `.cpp`** e **5 headers `.h`**, separando claramente **configuração**, **lógica pura de domínio (FSM)**, **parse/serialização de protocolo** e **infraestrutura embarcada (RTOS, sockets, GPIO)**:

| Arquivo | Responsabilidade | O que há dentro |
| :--- | :--- | :--- |
| [`platformio.ini`](../firmware/platformio.ini) | Receita de compilação e gravação | Define a placa (`esp32dev`), o framework (`arduino` sobre ESP-IDF), a biblioteca `ArduinoJson @ ^6.21.5`, avisos rigorosos (`-Wall -Wextra`) e o build extra `esp32dev_fault_t02`. |
| [`include/config_local.example.h`](../firmware/include/config_local.example.h) | Modelo versionado de configuração local | SSID, senha Wi-Fi, IP estático, gateway, máscara, opção de broadcast e IDs (`MU-01` / `CH-01`). Copiado localmente para `config_local.h` (ignorado no Git). |
| [`include/config.h`](../firmware/include/config.h) | Constantes do sistema | Inclui `config_local.h` (ou cai no exemplo se ainda não foi criado), define pinos, portas UDP, núcleos, prioridades DM, tamanhos de stack/fila e limites de buffer. |
| [`include/types.h`](../firmware/include/types.h) | Tipos de dados do domínio | Enums `EstadoOperacional`, `EstadoFisico`, `TipoEvento`; structs `EventoCmd`, `MetricasRT`, `EstadoCompartilhado`, `ResultadoFsm`; helpers de texto. |
| [`include/fsm.h`](../firmware/include/fsm.h) + [`src/fsm.cpp`](../firmware/src/fsm.cpp) | Máquina de Estados pura | Implementa os 5 estados e todas as transições `T01`–`T14`. **Não toca em Wi-Fi, sockets nem pinos**: apenas recebe estado + evento, atualiza o estado e devolve `ResultadoFsm` dizendo o que fazer. |
| [`include/protocol.h`](../firmware/include/protocol.h) + [`src/protocol.cpp`](../firmware/src/protocol.cpp) | Camada de protocolo JSON/UDP | Decodifica `TRIP`/`100/20` e `CMD_CHAVE` em memória estática (`StaticJsonDocument<1024>`), valida rigorosamente tipos/tamanhos e formata `EST_CHAVE` via `snprintf`. |
| [`src/main.cpp`](../firmware/src/main.cpp) | Integração RTOS, rede e hardware | Inicialização *fail-safe*, Wi-Fi STA, sockets BSD lwIP, criação das tarefas `T_ATUACAO`, `T_RX` e `T_SUP`, instrumentação de WCET (`esp_timer_get_time`), LEDs, debounce de botão e console serial. |

### 1.3 Por que PlatformIO + Arduino (sobre ESP-IDF) e chamadas nativas?

No ESP32, o framework `arduino` **não é um sistema separado** — ele roda **em cima do ESP-IDF** (o SDK oficial da Espressif, que já embute o kernel **FreeRTOS**, a pilha TCP/IP **lwIP** e o driver de Wi-Fi).

- Usar `framework = arduino` simplifica partes não críticas: `Serial.printf(...)`, `WiFi.begin(...)`, `pinMode(...)`, `millis()`.
- Onde **determinismo e tempo real importam**, chamamos diretamente as APIs nativas do FreeRTOS/ESP-IDF/lwIP:
  - `xTaskCreatePinnedToCore`, `xQueueSendToFront`, `xSemaphoreCreateMutex`, `vTaskDelayUntil` (FreeRTOS);
  - `gpio_set_level` (driver GPIO nativo do ESP-IDF);
  - `esp_timer_get_time` (timer de hardware de 1 µs);
  - `esp_wifi_set_ps(WIFI_PS_NONE)` e `esp_wifi_connect` (driver Wi-Fi nativo);
  - `socket`, `bind`, `recvfrom`, `sendto` (BSD Sockets do lwIP).

Essa combinação mantém o projeto curto e legível, mas com rigor de firmware de tempo real.

---

## 2. Fundamentos de Microcontroladores, Memória e C/C++ usados aqui

### 2.1 Como o ESP-WROOM-32 executa o programa

O ESP-WROOM-32 possui:
- **CPU**: Xtensa LX6 **dual-core** (Core 0 e Core 1) rodando a **240 MHz**;
- **Memória Flash** (4 MB): onde o código compilado (`firmware.bin`) fica gravado permanentemente;
- **Memória RAM (SRAM)** (~320 KB úteis para dados/pilhas/buffers): volátil, zera quando desliga a energia;
- **Não há sistema operacional de desktop**, não há memória virtual/swap e **não há *garbage collector***. Tudo o que você aloca em memória precisa caber em ~320 KB e ter tempo de execução previsível.

### 2.2 As 3 regiões de memória (e por que fugimos da Heap no caminho crítico)

Em C/C++ embarcado, toda variável vive em uma de três regiões da RAM:

1. **Memória Estática / Global (`.data` e `.bss`)**:
   - Reservada em tempo de compilação com endereço e tamanho fixos durante toda a vida do dispositivo.
   - **Custo em tempo de execução: zero** (não chama alocador, nunca falha por falta de memória em runtime, nunca fragmenta).
   - No nosso firmware, quase tudo vive aqui: `g_estado`, `g_docRx` (`StaticJsonDocument<1024>`), `rxBuf[513]`, `txBufAck[256]`, `txBufSup[256]`, `serialBuf[32]`.

2. **Pilha (*Stack*) de cada tarefa**:
   - Cada tarefa do FreeRTOS recebe uma fatia própria de RAM para suas variáveis locais e chamadas de função (no nosso caso, `4096` bytes para cada uma das 3 tarefas).
   - Se você declarar um array grande (ex.: 1 KB) como variável local *não estática* dentro de uma tarefa, ele come parte da stack daquela tarefa; se passar do limite, ocorre *stack overflow* (trava/reinicia o ESP32).
   - **Por isso** `rxBuf`, `txBufAck`, `txBufSup` e `serialBuf` foram declarados com `static` dentro das funções das tarefas: `static` dentro de uma função em C/C++ significa "visível apenas nesta função, mas armazenado em memória estática global, fora da stack". (Isso só é seguro porque cada uma dessas funções roda em **apenas uma** instância de tarefa — não há reentrância.)

3. **Heap (alocação dinâmica: `malloc`/`free`, `new`/`delete`, classe `String` do Arduino)**:
   - Aloca blocos de tamanho variável em tempo de execução.
   - **Por que é proibida no caminho crítico de um Sistema em Tempo Real?**
     1. **Tempo não determinístico**: procurar um bloco livre na lista da heap (e travar o mutex interno da heap) pode variar de poucos microssegundos a centenas de microssegundos dependendo do estado da memória.
     2. **Fragmentação**: após milhares de pacotes (ex.: `T-08` ou dias operando em uma subestação), a heap pode ficar cheia de "buracos" pequenos e falhar uma alocação mesmo tendo memória livre somada.
   - Por isso, no Core 1 (`T_RX` + `T_ATUACAO`), usamos **zero `String`**, **zero `new`/`malloc`**, **ArduinoJson v6 com `StaticJsonDocument`** e **`snprintf`** em buffer fixo.

### 2.3 Vocabulário de C/C++ que aparece no código

Se o professor apontar uma linha de código na tela, eis o que cada recurso de sintaxe significa:

- **`#pragma once`**: diretiva no topo de cada `.h` garantindo que o arquivo seja incluído no máximo uma vez por unidade de compilação (evita erro de redefinição de structs/funções).
- **`.h` (header) vs `.cpp` (implementação)**: o `.h` declara *o que existe* (assinaturas e structs) para outros arquivos usarem; o `.cpp` contém o código executável compilado separadamente e depois unido pelo *linker*.
- **`namespace { ... }` (namespace anônimo em `main.cpp` e `protocol.cpp`)**: torna funções e variáveis visíveis **apenas dentro daquele arquivo `.cpp`** (equivalente a `static` em nível de arquivo em C). Evita colisão de nomes e deixa claro o que é interno.
- **`constexpr` vs `#define`**:
  - `constexpr` (ex.: `constexpr uint8_t PIN_RELE = 25;`) cria constantes com **tipo verificado pelo compilador** e custo zero em runtime.
  - `#define` foi usado apenas onde o pré-processador precisa decidir em tempo de compilação (ex.: `#if USE_LIMITED_BROADCAST`, `#ifdef FAULT_INJECT_BOOT_SOCKET`, `#define WIFI_SSID ...`).
- **`#if __has_include("config_local.h")`** (em `config.h`): verifica em tempo de compilação se você já criou o arquivo local com sua senha de Wi-Fi. Se existir, usa `config_local.h`; se não existir, usa `config_local.example.h` e define `USANDO_CONFIG_EXEMPLO = 1` para imprimir um aviso no boot.
- **`enum class EstadoOperacional : uint8_t`**: enumeração fortemente tipada (exige escrever `EstadoOperacional::ABERTA`, não vira inteiro por acidente) ocupando apenas **1 byte** (`uint8_t`) em vez de 4 bytes.
- **`volatile bool g_emErro`**: diz ao compilador: *"esta variável pode ser alterada por outra tarefa/núcleo a qualquer momento; não faça cache dela em registrador da CPU, sempre leia o valor real da RAM"*.
- **`[[noreturn]] void entrar_erro_boot(...)`**: avisa ao compilador que a função nunca retorna (entra em loop infinito esperando `REBOOT` ou reset físico).
- **`memset(&st, 0, sizeof(st))` e `memcpy(dst, src, 4)`**: funções de baixo nível de C para zerar ou copiar um bloco contíguo de bytes em memória (determinísticas e muito rápidas).
- **`const T&` vs `T*` vs `const char*`**:
  - `const EventoCmd& ev`: passagem por referência constante (não copia a struct inteira e não permite alterá-la).
  - `char* buf`: ponteiro para o primeiro caractere de um array de texto mutável.
  - `const char*`: ponteiro para texto somente-leitura terminado pelo byte `'\0'` (NUL), que é como strings nativas de C funcionam (sem alocação dinâmica).
- **`snprintf(buf, bufSize, fmt, ...)`**: formata texto dentro de `buf` respeitando estritamente o limite `bufSize` (nunca estoura o buffer, diferente de `sprintf`).

---

## 3. Hardware, Pinos e Proteção *Fail-Safe*

### 3.1 Por que escolhemos esses pinos no ESP-WROOM-32?

No ESP32, nem todos os GPIOs são "livres":
- **Pinos de *strapping*** (`GPIO0`, `GPIO2`, `GPIO12`, `GPIO15`): seus níveis elétricos durante o boot controlam o modo de inicialização do chip (ex.: gravar firmware, tensão da Flash). Ligar um driver ou pull-down neles pode impedir o ESP32 de dar boot ou gerar pulsos indesejados na energização.
- **Pinos somente-entrada** (`GPIO34` a `GPIO39`): não possuem circuito de saída digital nem resistores internos de pull-up/pull-down.
- **UART0** (`GPIO1` e `GPIO3`): usados pela porta USB/Serial para gravação e monitor serial.

Por isso, o mapa em [`config.h`](../firmware/include/config.h) usa apenas GPIOs seguros:

| Pino | Constante | Direção | Papel | Versão TR-06 |
| :--- | :--- | :--- | :--- | :---: |
| `GPIO25` | `PIN_RELE` | Saída | Base do transistor NPN que aciona a bobina do relé 5 V (`HIGH`=FECHADA, `LOW`=ABERTA) | v1.0 |
| `GPIO26` | `PIN_TESTE` | Saída | Sobe em `T_RX` na chegada do pacote UDP e desce em `T_ATUACAO` logo após comutar `PIN_RELE` (medição de $T_{M6,\text{int}}$ no osciloscópio) | v1.1 |
| `GPIO27` | `PIN_LED_FECHADA` | Saída | LED Verde — aceso em `FECHADA`, apagado nos demais estados | v1.1 |
| `GPIO14` | `PIN_LED_TRIP` | Saída | LED Vermelho — aceso fixo em `BLOQUEADA_TRIP`, piscando rápido (200 ms) em `ERRO` | v1.1 |
| `GPIO33` | `PIN_LED_WIFI` | Saída | LED Azul — aceso fixo com Wi-Fi conectado, piscando (500 ms) em reconexão | v1.1 |
| `GPIO32` | `PIN_BTN_RESET` | Entrada (`INPUT_PULLUP`) | Botão físico de Reset Local (ativo em `LOW` quando pressionado contra `GND`) | v1.1 |

### 3.2 Por que o relé não pode ser ligado direto no pino do ESP32?

1. **Tensão e corrente**: um pino GPIO do ESP32 entrega 3,3 V e pouca corrente (máximo recomendado ~12–20 mA). A bobina do relé de 5 V (`HJR1-2CL-05V`, 0,20 W, resistência ~125 Ω) precisa de **5 V e ~40 mA**. Ligar direto queimaria o pino ou não acionaria o relé.
2. **Driver NPN em emissor comum (`BC337`)**:
   - Quando `GPIO25 = HIGH` (3,3 V), passa corrente pela base através do resistor de $1\text{ k}\Omega$: $I_B \approx \frac{3{,}3 - 0{,}7}{1000} = 2{,}6\text{ mA}$.
   - Como o transistor amplifica essa corrente ($\beta \gg 27$), ele entra em **saturação plena** (funciona como uma chave fechada para o `GND`), energizando a bobina com +5 V vindos do pino `VIN` (USB).
3. **Diodo *flyback* (`1N4007`) em antiparalelo com a bobina**:
   - A bobina do relé é um indutor. Quando o transistor corta bruscamente a corrente (ao abrir a chave), a energia magnética armazenada gera um pico reverso de tensão muito alto ($V = L\frac{di}{dt}$).
   - O diodo (com o cátodo ligado ao `+5 V`) oferece um caminho seguro para essa corrente circular e dissipar na bobina, protegendo o transistor e o ESP32.

### 3.3 Proteção *Fail-Safe* em duas camadas (Hardware + Software)

Em proteção de sistemas elétricos, **a posição segura de um disjuntor ao ligar a energia ou diante de falha é sempre `ABERTA`** (desenergizado). Garantimos isso em duas camadas complementares:

1. **Antes do software existir (Hardware)**: durante os primeiros milissegundos após ligar a alimentação (ou durante reset/gravação), os pinos do microcontrolador ficam em alta impedância (flutuando). O **resistor de *pull-down* de $10\text{ k}\Omega$** entre `GPIO25` e `GND` puxa a base do transistor firmemente para 0 V, impedindo qualquer "clique falso" (pulso espúrio) que fecharia o relé no boot.
2. **Na primeira linha do software (`setup()`)**: a primeira instrução executada em [`main.cpp`](../firmware/src/main.cpp) é `gpio_inicializar_fail_safe()`, que configura `PIN_RELE` como saída e escreve `0` (`LOW`) imediatamente, antes de abrir Serial, Wi-Fi ou FreeRTOS. Além disso, qualquer entrada em `ERRO` (`T02` ou `T13`) força `PIN_RELE = LOW`.

### 3.4 Por que `gpio_set_level()` em vez de `digitalWrite()` no caminho crítico?

- `digitalWrite()` é uma função de conveniência do framework Arduino que faz validações extras (checa se o pino tem PWM/DAC anexado, tabela de mapeamento de periféricos etc.).
- `gpio_set_level()` é a função direta do driver GPIO do ESP-IDF, escrevendo quase diretamente no registrador de hardware do pino (sub-microssegundo).
- Usamos `gpio_set_level()` nos dois pinos de tempo real (`PIN_RELE` e `PIN_TESTE`) e `digitalWrite()` nos LEDs em `T_SUP`, onde não há restrição de microssegundos.

### 3.5 Botão físico de Reset Local e *Debounce* sem `delay()`

- **Por que `INPUT_PULLUP`?** Quando o botão (Normalmente Aberto) está solto, um resistor interno liga `GPIO32` a 3,3 V (`HIGH`). Quando o usuário aperta o botão, o pino encosta no `GND` (`LOW`). Isso evita precisar de um resistor externo só para o botão.
- **O que é *bouncing* (repique)?** Quando dois contatos metálicos de um botão se encostam, eles quicam mecanicamente por alguns milissegundos, gerando vários pulsos rápidos `HIGH`/`LOW`. Além disso, o ensaio `T-05` exige explicitamente ignorar toques rápidos de ruído `< 50 ms`.
- **Como o firmware resolve em `T_SUP` sem travar nada?**
  - `T_SUP` amostra `PIN_BTN_RESET` uma vez a cada ciclo de **100 ms**.
  - Só dispara `EV_RESET_LOCAL` quando lê `LOW` em **2 ciclos consecutivos** (`BTN_DEBOUNCE_SAMPLES = 2` → botão pressionado por pelo menos 100 ms contínuos, rejeitando 100% dos ruídos `< 50 ms`).
  - A variável `btnLatched` trava o disparo até o botão ser solto (`HIGH`), garantindo que segurar o botão pressionado por 2 segundos gere **apenas 1 evento** `EV_RESET_LOCAL`, e não uma rajada contínua.

---

## 4. Arquitetura de Tempo Real — FreeRTOS Dual-Core

### 4.1 O que é um RTOS e como funciona o escalonamento aqui?

Um **RTOS (*Real-Time Operating System*)** como o **FreeRTOS** não existe para ser "mais rápido na média", e sim para ser **previsível no pior caso (determinístico)**.

No ESP32, o FreeRTOS funciona com:
- **Escalonamento preemptivo baseado em prioridades fixas**: se uma tarefa de prioridade maior ficar pronta (por exemplo, um dado chegou numa fila), o kernel **interrompe imediatamente** (*preempta*) a tarefa de prioridade menor naquele núcleo e entrega a CPU à mais prioritária.
- **Número maior = prioridade maior** (no FreeRTOS, `0` é a tarefa ociosa `IDLE`; no nosso firmware: `20 > 18 > 5`).
- **Tick do sistema**: interrupção periódica de relógio a cada **1 ms** (`1 kHz`), usada para acordar tarefas em espera temporizada (`vTaskDelayUntil`, timeouts).

### 4.2 Separação física dos dois núcleos (Core 0 vs. Core 1)

O ESP-WROOM-32 tem dois núcleos independentes. Usamos `xTaskCreatePinnedToCore(...)` para **fixar cada tarefa em um núcleo específico**, evitando migração imprevisível e isolando o caminho crítico:

```text
+-----------------------------------+      +------------------------------------+
|  CORE 0 — Rede e Supervisão       |      |  CORE 1 — Caminho Crítico (Hard RT)|
|  (Soft Real-Time)                 |      |  (100% dedicado à proteção/atuação)|
|                                   |      |                                    |
|  [wifi]      (ESP-IDF, prio 23)   |      |  [T_ATUACAO]  (prio 20, D=1,0 ms)  |
|  [tiT/lwIP]  (ESP-IDF, prio 18)   | ===> |       ^  \                         |
|                                   | UDP  |       |   \ g_filaAck (não bloq.)  |
|  [T_TX_ACK]  (prio 15, D=10 ms)   | <----+-------+----+                       |
|   - Envia ACK 103/1 sem travar C1 |      |       | g_filaCmd (Queue, 16)      |
|                                   |      |  [T_RX]       (prio 18, D=1,5 ms)  |
|  [T_SUP]     (prio 5, T=100 ms)   |      |                                    |
|   - Batimento 1.000 ms (10 ciclos)|      |  (loopTask deletada no fim de      |
|   - Reconexão Wi-Fi               |      |   setup() com vTaskDelete(nullptr))|
|   - LEDs, Botão Reset, Serial/Log |      |                                    |
+-----------------------------------+      +------------------------------------+
                \                                         /
                 +-----> [g_estado + g_mutexEstado] <----+
                          (Mutex com Herança de Prioridade)
```

**Por que essa divisão é tão importante?**
1. **Isolamento de operações lentas**: escrever na porta serial (UART a 115.200 baud leva ~87 µs por caractere!), checar status de Wi-Fi, tentar reconexão e piscar LEDs rodam na `T_SUP` no **Core 0**, com prioridade baixa (`5`). Mesmo que a serial demore alguns milissegundos, o **Core 1 nem sente**.
2. **Isolamento da pilha de rede**: no ESP32, as tarefas `wifi` (prio 23) e `tiT` (pilha TCP/IP lwIP, prio 18) já nascem fixadas no **Core 0** por padrão. Ao colocar `T_RX` e `T_ATUACAO` no **Core 1**, o núcleo de atuação nunca é preemptado por pacotes Wi-Fi de terceiros, beacons do roteador ou tráfego de supervisão.
3. **Por que deletamos a `loopTask` com `vTaskDelete(nullptr)` no final do `setup()`?**
   - No framework Arduino-ESP32, `setup()` e `loop()` rodam dentro de uma tarefa criada automaticamente chamada `loopTask` (no Core 1, prioridade 1).
   - Como não usamos `loop()`, encerrar `loopTask` ao final de `setup()` libera a stack dela (8 KB de RAM!) e garante que **somente** `T_ATUACAO` e `T_RX` existem no Core 1 (além da tarefa `IDLE1` do kernel).

### 4.3 Atribuição de prioridades por *Deadline Monotonic* (DM)

A política **Deadline Monotonic (DM)** é ótima para escalonamento preemptivo de prioridades fixas quando o prazo relativo $D_i$ pode ser menor ou igual ao período $T_i$: **quanto menor o prazo relativo ($D_i$), maior a prioridade**.

| Tarefa | Núcleo | Criticidade | $T$ / $T_{\min}$ | Prazo $D$ | Prioridade | Justificativa |
| :--- | :---: | :--- | :---: | :---: | :---: | :--- |
| `T_ATUACAO` | Core 1 | Hard / Esporádica | 1,0 ms (rajada M2) | **1,0 ms** | **20** | Comuta `PIN_RELE` imediatamente via `gpio_set_level()` e enfileira o ACK de forma não bloqueante para `T_TX_ACK` (zero I/O de rede no Core 1). |
| `T_RX` | Core 1 | Hard / Esporádica | 1,0 ms (rajada M2) | **1,5 ms** | **18** | Lê o datagrama UDP, valida JSON e deposita na fila. Se `T_ATUACAO` estiver pronta, `T_RX` cede a CPU imediatamente. |
| `T_TX_ACK` | Core 0 | Soft / Esporádica | 1,0 ms | **10,0 ms** | **15** | Consome `g_filaAck` e despacha o `sendto()` do ACK `EST_CHAVE` no Core 0, evitando que espera na pilha lwIP bloqueie o Core 1. |
| `T_SUP` | Core 0 | Soft / Periódica | 100 ms (heartbeat 1.000 ms) | **50,0 ms** | **5** | Supervisão, LEDs, botão, serial e batimento periódico; nunca compete com o Core 1 e fica abaixo de `wifi`/`tiT`/`T_TX_ACK` no Core 0. |

### 4.4 Fila de comandos (`g_filaCmd`) e prioridade absoluta do `TRIP`

As tarefas `T_RX` e `T_ATUACAO` se comunicam por uma **`Queue` do FreeRTOS** (`xQueueCreate(16, sizeof(EventoCmd))`):

- **Cópia por valor de struct fixa**: `EventoCmd` tem apenas 4 campos (`tipo`, `idEvento`, `idRequisicao`, `tRxUs`). O FreeRTOS copia esses poucos bytes para dentro de um buffer estático interno da fila — zero alocação dinâmica e zero ponteiro solto.
- **`T_ATUACAO` dorme com 0% de CPU**: enquanto não chega comando, `T_ATUACAO` fica bloqueada em `xQueueReceive(g_filaCmd, &ev, portMAX_DELAY)`.
- **Preempção instantânea**: assim que `T_RX` (prio 18) coloca um evento na fila, o FreeRTOS acorda `T_ATUACAO` (prio 20) e realiza a troca de contexto **imediatamente** no Core 1.
- **Prioridade do `TRIP` na fila (`xQueueSendToFront` vs `xQueueSendToBack`)**:
  - Comandos manuais (`CMD_CHAVE`) e `RESET_LOCAL` vão para o **final** da fila (`xQueueSendToBack`).
  - Disparos de proteção (`TRIP_INICIO`, `TRIP_FIM`) e `FALHA_CRITICA` vão para a **frente** da fila (`xQueueSendToFront`), furando qualquer fila pendente de comandos do Módulo 3.
  - **Proteção contra fila cheia**: se por algum motivo a fila de 16 posições estiver completamente lotada (ex.: rajada extrema de comandos manuais) quando chegar um `TRIP`, `T_RX` remove o item mais antigo (`xQueueReceive(..., 0)`) e insere o `TRIP` na frente. **Um disparo de proteção nunca é descartado por fila cheia.**

### 4.5 Mutex (`g_mutexEstado`) e proteção contra Inversão de Prioridade

A estrutura `g_estado` (`EstadoCompartilhado`) é lida e escrita por tarefas nos dois núcleos (`T_ATUACAO` e `T_RX` no Core 1; `T_SUP` no Core 0). Sem proteção, uma tarefa poderia ler metade da struct antes de uma atualização e metade depois (*data race*).

- **Por que `xSemaphoreCreateMutex()` e não semáforo binário?**
  - Um **Mutex** no FreeRTOS implementa **Herança de Prioridade (*Priority Inheritance*)**.
  - **O que é Inversão de Prioridade?** Imagine que `T_SUP` (prio 5) pegue o bloqueio; enquanto ela está dentro da seção crítica, `T_ATUACAO` (prio 20) tenta pegar o mesmo bloqueio e fica bloqueada esperando `T_SUP`. Sem herança de prioridade, uma tarefa de prioridade intermediária (ex.: prio 10) poderia preemptar `T_SUP`, atrasando indefinidamente `T_ATUACAO` (prio 20)!
  - Com **Herança de Prioridade**, o FreeRTOS eleva temporariamente a prioridade de `T_SUP` para `20` enquanto ela segura o mutex, garantindo que ela termine a seção crítica o mais rápido possível e devolva o recurso a `T_ATUACAO`.
- **Regra de ouro da seção crítica mínima (baixo bloqueio $B$)**:
  - Nunca chamamos `sendto()`, `Serial.printf()`, `WiFi.status()` ou `delay()` segurando `g_mutexEstado`!
  - Dentro do mutex fazemos apenas cópias rápidas de variáveis em RAM (`snap = g_estado;`), execução da FSM pura e atualização de contadores/GPIO. Todo I/O de rede ou serial acontece **depois** de chamar `xSemaphoreGive(g_mutexEstado)`.
  - Por isso, o termo de bloqueio $B$ na análise RTA é minúsculo (estimado em $0{,}02\text{ ms}$).

### 4.6 Por que `vTaskDelayUntil` em vez de `vTaskDelay` em `T_SUP`?

Considere a diferença entre as duas funções em uma tarefa que precisa rodar a cada 100 ms:

- **`vTaskDelay(pdMS_TO_TICKS(100))`** (atraso **relativo**): espera 100 ms *a partir do fim* da iteração atual. Se a iteração levou 2 ms executando (ex.: imprimindo na serial + enviando UDP), o período real vira `102 ms`. Em 10 ciclos (batimento de 1 s), já acumulou `+20 ms` de erro e estoura a tolerância de `1.000 ± 20 ms`!
- **`vTaskDelayUntil(&xLastWakeTime, pdMS_TO_TICKS(100))`** (atraso **absoluto**): mantém o carimbo `xLastWakeTime` e soma exatamente `100` ticks a ele. Se a iteração levou 2 ms, a tarefa dorme apenas **98 ms**, acordando sempre na grade exata (`t = 100, 200, 300, ..., 1000 ms`).

Além disso, na `T_SUP` tomamos mais dois cuidados para garantir jitter mínimo no ensaio `T-08` (`1.000 ± 20 ms` durante 10 minutos):
1. O envio do batimento `EST_CHAVE` ocorre **logo no início do 10º ciclo**, **antes** de checar Wi-Fi, ler botão, atualizar LEDs ou imprimir logs na serial — assim a variação no tempo dessas outras etapas não desloca o instante de transmissão do pacote.
2. `contCiclos` começa em `HEARTBEAT_EVERY_N_CYCLES - 1` (`9`), de modo que o **primeiro batimento sai imediatamente** no primeiro ciclo após o boot (sem obrigar o Módulo 3 ou o ensaio `T-01` a esperar 1 s parado à toa), e a partir daí repete rigorosamente a cada 10 ciclos = 1.000 ms.

---

## 5. Rede Wi-Fi, Protocolo UDP/JSON e BSD Sockets (lwIP)

### 5.1 Configuração de Wi-Fi voltada para baixa latência

Em `wifi_iniciar_sta()` ([`main.cpp`](../firmware/src/main.cpp)), cada chamada tem um propósito específico:

| Chamada | Por que está ali? |
| :--- | :--- |
| `WiFi.persistent(false)` | Impede o ESP32 de gravar SSID/senha na memória Flash NVS a cada boot (evita desgaste da Flash e pausas imprevisíveis de escrita em Flash). |
| `WiFi.mode(WIFI_STA)` | Opera apenas como estação cliente (desliga modo Access Point desnecessário). |
| `WiFi.setAutoReconnect(false)` | Desliga a reconexão automática opaca do framework Arduino para que a própria `T_SUP` controle a reconexão de forma previsível e não bloqueante (`esp_wifi_connect()` a cada 3 s). |
| `WiFi.config(ip, gw, mask)` | Define **IPv4 estático** fora da faixa DHCP: elimina atraso de negociação DHCP no boot/reconexão e garante um IP fixo conhecido pelo Módulo 2 e pelo simulador. |
| `WiFi.setSleep(false)` + `esp_wifi_set_ps(WIFI_PS_NONE)` | **Crítico para tempo real!** Por padrão, o rádio Wi-Fi do ESP32 entra em economia de energia (*Modem Sleep*), desligando o receptor entre beacons do roteador (tipicamente a cada 100–300 ms). Isso adicionaria atrasos de dezenas ou centenas de ms a um `TRIP`! Desativar o *power save* (inclusive novamente após cada reconexão) mantém o rádio acordado 100% do tempo. |
| Espera limitada a `WIFI_BOOT_WAIT_MS` (4 s) | O `TR-06` (transição `T03`) determina que o atuador deve concluir a inicialização e entrar em `ABERTA` **mesmo se o roteador estiver desligado no momento do boot**, reconectando depois em segundo plano via `T_SUP`. |

**Perda de Wi-Fi como *flag* ortogonal (`wifiConectado`)**:
Se o roteador desligar enquanto a chave está `FECHADA` ou `BLOQUEADA_TRIP`, o atuador **não pode** trocar de estado operacional nem abrir/fechar o relé sozinho — isso causaria um desligamento indevido da subestação ou quebraria o intertravamento! Por isso, a conectividade Wi-Fi não é um estado da FSM; é uma *flag* booleana atualizada em `T_SUP`. Quando a rede cai, o último estado físico do relé permanece intacto (`T-07`), o LED azul pisca a cada 500 ms, `T_SUP` chama `esp_wifi_connect()` a cada 3 s e, ao voltar, retoma normalmente os batimentos na porta `5002` e a escuta na porta `5006`.

### 5.2 Por que UDP em vez de TCP?

- **TCP** exige handshake de 3 vias, mantém estado de conexão, não suporta *broadcast* (1 para muitos) e sofre de ***head-of-line blocking*** (se um pacote se perde, a pilha segura os seguintes esperando retransmissão e backoff exponencial, o que destrói prazos de 10 ms).
- **UDP** envia e entrega cada datagrama individualmente sem conexão, com latência mínima e suporte nativo a *broadcast* (necessário para o Módulo 3 e demais ouvintes na porta `5002`).
- Como o UDP não garante entrega por si só, a confiabilidade é tratada na camada de aplicação de acordo com a criticidade:
  - **Módulo 2 (`TRIP`)**: envia uma **rajada de 3 a 5 pacotes idênticos com 1 ms de intervalo** (tolerância a perda imediata sem esperar timeout).
  - **Módulo 3 (`CMD_CHAVE`)**: envia comandos absolutos (`ABRIR`/`FECHAR`) com `idRequisicao` e reenvia até 3 vezes a cada 100 ms se não receber `EST_CHAVE` com o mesmo `idRequisicao`.

### 5.3 BSD Sockets (`lwip/sockets.h`) em detalhe

Em vez da classe `WiFiUDP` do Arduino, encapsulamos a API nativa de sockets do lwIP em duas funções curtas (`udp_iniciar_sockets` e `udp_enviar_est_chave`).

**Por que BSD Sockets em vez de `WiFiUDP`?**
1. **Zero *polling* (orientado a evento)**: `WiFiUDP::parsePacket()` é não bloqueante; para não travar o watchdog do Core 1, o código precisaria chamar `vTaskDelay(1)` a cada volta do loop, adicionando até **1 ms de latência/jitter artificial** antes mesmo de ler o `TRIP` (metade do orçamento interno de 2 ms!). Com `recvfrom()`, `T_RX` dorme consumindo **0% de CPU** e acorda em microssegundos assim que o pacote chega.
2. **Zero alocação dinâmica (heap)**: internamente, a implementação de `WiFiUDP` no Arduino-ESP32 aloca/desaloca um buffer `cbuf` na heap com `new`/`delete` a cada pacote recebido. Com `recvfrom()`, os dados vão direto para `static uint8_t rxBuf[513]`.
3. **Fidelidade ao TR-06**: a Tabela 9 do `TR-06_Modulo6.tex` já especifica explicitamente `recvfrom` sobre `rxBuf[512]`.

**O que faz cada chamada em `udp_iniciar_sockets()`:**
- `socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP)`: cria um descritor de socket IPv4 (`AF_INET`) para datagramas UDP (`SOCK_DGRAM`).
- `SO_REUSEADDR = 1`: permite reutilizar a porta `5006` sem erro após reinicializações rápidas.
- `SO_RCVTIMEO = 500 ms`: define timeout no `recvfrom()`. Quando chegam pacotes, `recvfrom()` retorna imediatamente (0 atraso extra). Quando não chega nada por 500 ms, ele retorna `-1` com `errno == EAGAIN` / `EWOULDBLOCK`, permitindo que `T_RX` verifique a flag `g_emErro` e continue o loop. Se retornar erro real diferente de timeout/interrupção/memória temporária, `T_RX` enfileira `FALHA_CRITICA` (`T13`).
- `htons(UDP_PORT_RX)` / `htonl(INADDR_ANY)`: converte números do formato da CPU (*little-endian*) para a ordem de bytes padrão de rede (*big-endian*, *Host-to-Network Short/Long*).
- `bind(g_sockRx, ...)`: associa o socket RX à porta `5006` em qualquer interface local (`INADDR_ANY`), recebendo tanto pacotes *unicast* quanto *broadcast*.
- **Por que dois sockets TX separados (`g_sockTxAck` e `g_sockTxSup`)?**
  - `T_ATUACAO` (Core 1) envia confirmações imediatas (`ACK`) e `T_SUP` (Core 0) envia batimentos periódicos de 1 s.
  - Em lwIP, chamar `sendto()` no mesmo descritor de socket simultaneamente a partir de duas tarefas em núcleos diferentes pode gerar contenção ou comportamento indefinido. Criar dois descritores separados (custo irrisório) elimina qualquer necessidade de mutex de rede entre Core 1 e Core 0.
- **`SO_BROADCAST = 1` e endereço de broadcast**:
  - Sem `SO_BROADCAST = 1`, o lwIP recusa enviar para endereços de broadcast.
  - Por padrão (`USE_LIMITED_BROADCAST = 0`), calculamos o **broadcast direcionado da sub-rede**: `(ip & mask) | (~mask)` (ex.: para `192.168.1.50 / 255.255.255.0`, resulta em `192.168.1.255`). Ele é preferível a `255.255.255.255` porque alguns roteadores e pilhas de rede do Windows filtram ou entregam pior broadcast limitado entre interfaces. Caso um roteador específico exija `255.255.255.255`, basta mudar `USE_LIMITED_BROADCAST` para `1` em `config_local.h`.

### 5.4 Camada de protocolo JSON (`protocol.cpp`) — Validação e Robustez (`T-06`)

Os três contratos JSON suportados são:

1. **Entrada `101/1` — `TRIP` (Módulo 2 → Módulo 6, UDP `5006`)**:
   ```json
   {"tipo":"TRIP","idEvento":1,"idMU":"MU-01","funcao":50,"fases":["A"],"corrente":15.4,"estado":"INICIO","timestampMs":123400}
   ```
   - Campos obrigatórios verificados: `tipo` (`"TRIP"` ou `"100/20"`, garantindo compatibilidade com o TR-02), `idMU` (string não vazia), `idEvento` (inteiro não negativo estrito), `estado` (`"INICIO"` ou `"FIM"`).
   - Campos extras (`funcao`, `fases`, `corrente`, `timestampMs` ou futuros campos) são ignorados silenciosamente sem erro.

2. **Entrada `103/2` — `CMD_CHAVE` (Módulo 3 → Módulo 6, UDP `5006`)**:
   ```json
   {"tipo":"CMD_CHAVE","origem":"MODULO3","idChave":"CH-01","acao":"FECHAR","idRequisicao":41,"timestampMs":123450}
   ```
   - Campos obrigatórios verificados: `tipo == "CMD_CHAVE"`, `idChave` (string não vazia), `acao` (`"ABRIR"` ou `"FECHAR"`), `idRequisicao` (inteiro não negativo estrito).

3. **Saída `103/1` — `EST_CHAVE` (Módulo 6 → Módulo 3, UDP `5002` broadcast)**:
   ```json
   {"tipo":"EST_CHAVE","idChave":"CH-01","estado":"ABERTA","bloqueadaTrip":true,"idRequisicao":41,"timestampMs":124120}
   ```
   - Formatado com `snprintf` diretamente em buffer estático (`txBufAck[256]` / `txBufSup[256]`): previsível, muito mais rápido que montar um `JsonDocument` e com zero uso de heap.
   - Tanto a **Confirmação (ACK)** quanto o **Batimento (1 s)** usam exatamente esse mesmo payload (conforme [`adr/0002-correlacao-ack-e-heartbeat-sem-alterar-contrato.md`](adr/0002-correlacao-ack-e-heartbeat-sem-alterar-contrato.md)), preservando 100% de compatibilidade com o Módulo 3.

**Detalhes sutis de robustez em `protocol.cpp` e `task_rx`:**
- **Por que `rxBuf` tem `512 + 1 = 513` bytes?**
  - Em UDP, se você pedir ao `recvfrom()` para ler no máximo 512 bytes e chegar um pacote malicioso de 700 bytes, o socket devolve `n = 512` (truncando o resto). Pedindo `513` bytes, qualquer pacote maior que 512 bytes retorna `n == 513 > RX_BUF_MAX_BYTES`, permitindo detectá-lo e descartá-lo explicitamente antes mesmo de chamar o parser JSON (cobre o caso `payload_acima_512b` do `T-06`).
- **Por que `ArduinoJson` v6 (`^6.21.5`) e não v7?**
  - Na v7, `StaticJsonDocument` foi substituído por `JsonDocument`, que aloca dinamicamente na heap. Fixar na v6 garante `StaticJsonDocument<1024> g_docRx` inteiramente em memória estática (zero `malloc`/`free` no Core 1).
- **Por que `ler_uint32_estrito` rejeita `bool` explicitamente (`if (v.isNull() || v.is<bool>()) return false;`)?**
  - Em C++/ArduinoJson, um valor booleano `true` pode ser implicitamente convertido para o inteiro `1`. Sem essa checagem, um pacote malformado com `"idEvento": true` passaria como `idEvento = 1`.
- **Diferença entre `totalDescartes` e `totalIgnorados`**:
  - Pacote corrompido, truncado, `> 512 B`, UTF-8 inválido, campo ausente ou tipo errado → retorna `ResultadoParse::INVALIDO` e incrementa **`totalDescartes`**.
  - Pacote válido, mas destinado a outra unidade (`MU-02` ou `CH-02`) → retorna `ResultadoParse::OUTRO_DISPOSITIVO` e incrementa **`totalIgnorados`**.
  - Ambos os casos baixam `PIN_TESTE` imediatamente e **nunca** entram na fila de atuação.

---

## 6. Máquina de Estados Formal (`T01`–`T14`)

### 6.1 Estado Operacional vs. Estado Físico da Chave

Este é um dos conceitos mais importantes para explicar com clareza (veja [`../GLOSSARY.md`](../GLOSSARY.md)):

- **Estado Físico da Chave (`estadoChave`)**: posição elétrica real do relé — apenas **`ABERTA`** (`PIN_RELE = LOW`) ou **`FECHADA`** (`PIN_RELE = HIGH`). É o campo `"estado"` enviado no pacote `EST_CHAVE`.
- **Estado Operacional (`estadoOp`)**: situação completa da máquina de estados — 5 estados mutuamente exclusivos:
  1. `INICIALIZACAO` (relé `LOW`, `estadoChave = ABERTA`, `bloqueadaTrip = false`)
  2. `ABERTA` (relé `LOW`, `estadoChave = ABERTA`, `bloqueadaTrip = false`)
  3. `FECHADA` (relé `HIGH`, `estadoChave = FECHADA`, `bloqueadaTrip = false`)
  4. `BLOQUEADA_TRIP` (relé `LOW`, `estadoChave = ABERTA`, `bloqueadaTrip = true`)
  5. `ERRO` (relé `LOW`, `estadoChave = ABERTA`, `bloqueadaTrip = false`)

Note por que `BLOQUEADA_TRIP` existe separado de `ABERTA`: em ambos o relé está fisicamente aberto (`LOW`), mas em `BLOQUEADA_TRIP` vigora o **Intertravamento (*lockout*)** que impede o operador de fechar o disjuntor sobre um curto-circuito ainda ativo.

### 6.2 Todas as 14 transições implementadas

| ID | Origem → Destino | Evento disparador | O que o firmware faz | Envia ACK? |
| :---: | :--- | :--- | :--- | :---: |
| **T01** | `[*] → INICIALIZACAO` | Energização / reset | `gpio_inicializar_fail_safe()` (`PIN_RELE=LOW`), `fsm_inicializar()`, cria Mutex/Queue, inicia Wi-Fi e sockets UDP. | Não |
| **T02** | `INICIALIZACAO → ERRO` | Falha ao criar Mutex, Queue, sockets ou tasks | `entrar_erro_boot()`: garante `PIN_RELE=LOW`, pisca LED vermelho (200 ms), aceita apenas `STATS` e `REBOOT`. | Não |
| **T03** | `INICIALIZACAO → ABERTA` | Recursos RTOS e sockets criados (com ou sem Wi-Fi) | `fsm_concluir_inicializacao()`, inicia `T_ATUACAO`, `T_RX` e `T_SUP` em modo *fail-safe* `ABERTA`. | Não (1º batimento sai logo em `T_SUP`) |
| **T04** | `ABERTA → FECHADA` | `CMD_CHAVE (FECHAR)` | `PIN_RELE = HIGH`, `estadoChave = FECHADA`, salva `ultimoIdReq`, acende LED verde (via `T_SUP`). | Sim |
| **T05** | `ABERTA → ABERTA` | `CMD_CHAVE (ABRIR)` | Mantém `PIN_RELE = LOW` (**idempotência** de reenvios do M3), salva `ultimoIdReq`. | Sim |
| **T06** | `ABERTA → BLOQUEADA_TRIP` | `TRIP (INICIO)` | Mantém `PIN_RELE = LOW`, ativa `bloqueadaTrip = true`, salva `idEventoAtivo`, acende LED vermelho. | Sim |
| **T07** | `FECHADA → ABERTA` | `CMD_CHAVE (ABRIR)` | `PIN_RELE = LOW`, `estadoChave = ABERTA`, salva `ultimoIdReq`, apaga LED verde. | Sim |
| **T08** | `FECHADA → FECHADA` | `CMD_CHAVE (FECHAR)` | Mantém `PIN_RELE = HIGH` (**idempotência** de reenvios do M3), salva `ultimoIdReq`. | Sim |
| **T09** | `FECHADA → BLOQUEADA_TRIP` | `TRIP (INICIO)` **(caminho crítico)** | **`PIN_RELE = LOW` imediatamente**, `estadoChave = ABERTA`, `bloqueadaTrip = true`, salva `idEventoAtivo`, envia `EST_CHAVE` *depois* de abrir o relé. | Sim |
| **T10** | `BLOQUEADA_TRIP → BLOQUEADA_TRIP` | `TRIP (INICIO)` repetido **ou** `CMD_CHAVE (ABRIR)` | Mantém `PIN_RELE = LOW` e `bloqueadaTrip = true`. Se foi rajada do M2: **não** envia ACK redundante (`enviarAck=false`). Se foi `ABRIR` do M3: salva `ultimoIdReq` e envia ACK (`enviarAck=true`). | M2: Não / M3: Sim |
| **T11** | `BLOQUEADA_TRIP → BLOQUEADA_TRIP` | `CMD_CHAVE (FECHAR)` | **Rejeita fechamento (*lockout*)**, mantém `PIN_RELE = LOW`, incrementa `totalRejeicoes`, salva `ultimoIdReq` e responde imediatamente com `estado="ABERTA", bloqueadaTrip=true`. | Sim |
| **T12** | `BLOQUEADA_TRIP → ABERTA` | `TRIP (FIM)` **ou** Reset Local (botão/serial) | `bloqueadaTrip = false`, **mantém `PIN_RELE = LOW` (não fecha sozinha!)**, apaga LED vermelho. | Sim |
| **T13** | `OPERACAO → ERRO` | Falha crítica interna (erro de socket ou comando `FAULT`) | `PIN_RELE = LOW` (*fail-safe*), `g_emErro = true`, para de aceitar comandos e de publicar batimentos, LED vermelho piscando (200 ms). | Não |
| **T14** | `ERRO → INICIALIZACAO` | Reset físico (`EN`) ou comando serial `REBOOT` | `ESP.restart()` reinicia completamente o microcontrolador voltando para `T01`. | Não |

**Eventos fora da tabela**: `TRIP (FIM)` ou `RESET_LOCAL` recebidos em `ABERTA` ou `FECHADA` não fazem nada e não geram ACK (são ignorados de forma segura). Em `ERRO`, nenhum comando de rede ou botão é aceito — exige reinicialização explícita (`T14`).

### 6.3 Por que `fsm.cpp` é uma função pura desacoplada?

Repare que [`fsm.cpp`](../firmware/src/fsm.cpp) não inclui `<Arduino.h>`, `<WiFi.h>` nem `<lwip/sockets.h>`. Ele recebe `EstadoCompartilhado&` e `EventoCmd`, aplica a transição e retorna uma struct `ResultadoFsm` (`alterarRele`, `nivelReleHigh`, `enviarAck`, `idTransicao`).
- **Vantagem 1 (clareza e auditoria)**: você consegue conferir as 14 transições da tabela do TR-06 linha por linha em um único arquivo limpo.
- **Vantagem 2 (ordem de execução garantida)**: `task_atuacao()` usa `ResultadoFsm` para garantir que `rele_escrever(...)` aconteça **antes** de baixar `PIN_TESTE`, **antes** de soltar o mutex e **antes** de montar/enviar o pacote UDP de ACK.

---

## 7. Instrumentação Temporal, WCET Empírico e RTA

### 7.1 Como o firmware mede o tempo com resolução de 1 µs?

Usamos **`esp_timer_get_time()`**, que lê diretamente o temporizador de hardware de 64 bits do ESP32 em **microssegundos (µs)** desde o boot (não sofre rollover em ~292 mil anos e tem custo de leitura < 1 µs).

Para validação externa sem precisar sincronizar relógios entre PC e ESP32, usamos o **`PIN_TESTE` (`GPIO26`)**:
- Sobe (`HIGH`) imediatamente ao sair de `recvfrom()` em `T_RX`;
- Desce (`LOW`) imediatamente após `rele_escrever()` em `T_ATUACAO` (ou imediatamente se o pacote for descartado/ignorado em `T_RX`).
- A largura desse pulso no osciloscópio corresponde diretamente a **$T_{M6,\text{int}}$**!

### 7.2 O que significa cada métrica exibida no comando `STATS` (`[WCET_US]`)

O firmware guarda sempre o **máximo observado (pior caso)** em microssegundos — nunca apenas a média, pois em Sistemas em Tempo Real um único atraso fora do prazo já viola o requisito:

| Campo em `[WCET_US]` | Variável | O que mede exatamente | Para que serve |
| :--- | :--- | :--- | :--- |
| `T_RX` | `wcetRxUs` | Tempo de `T_RX` da saída de `recvfrom()` até o fim de `protocol_decodificar_pacote()`, **antes** de chamar `xQueueSend`. | **Valor empírico de $C_{\text{RX}}$ na RTA.** Medir antes da fila é fundamental: como `T_ATUACAO` (prio 20) preempta `T_RX` (prio 18) no momento do `xQueueSend`, medir depois contaminaria $C_{\text{RX}}$ com a execução de `T_ATUACAO`! |
| `T_AT_CRIT` | `wcetAtuacaoCritUs` | Tempo de `T_ATUACAO` do retorno de `xQueueReceive` até a escrita em `PIN_RELE` e descida de `PIN_TESTE`. | Mostra quão rápido o relé é efetivamente comandado (sem incluir o envio UDP de confirmação). |
| `T_AT_TOT` | `wcetAtuacaoTotalUs` | Tempo completo de uma execução de `T_ATUACAO`, incluindo o enfileiramento não bloqueante em `g_filaAck`. | **Valor empírico de $C_{\text{ATUACAO}}$ na RTA** (`113 µs` = `0,113 ms` após mover `sendto()` para `T_TX_ACK` no Core 0; antes chegava a `4.023 µs`!). |
| `T_M6_INT` | `wcetIntTotalUs` | Tempo total interno do recebimento em `T_RX` até a comutação efetiva em `PIN_RELE` (`tAtuadoUs - ev.tRxUs`). | Comprova diretamente o requisito **$T_{M6,\text{int}} \le 2.000\text{ }\mu\text{s}$ (2 ms)**. Medido real em 1.000 ciclos: **`585 µs` (`0,585 ms`)**! |
| `T_SUP` | `wcetSupUs` | Tempo total de um ciclo completo da `T_SUP` no Core 0 (batimento + Wi-Fi + botão + serial + LEDs). | **Valor empírico de $C_{\text{SUP}}$ na tabela de tarefas** (`18,15 ms` incluindo UART0, com folga frente a $D_{\text{SUP}} = 50\text{ ms}$). |

### 7.3 RTA recalculada com os WCETs reais medidos no ensaio `T-08` (Seção 3.5 do TR-06)

A medição empírica real no ESP-WROOM-32 mostrou o valor prático da engenharia de tempo real: na 1ª bateria de 1.000 ciclos, chamar `sendto()` dentro de `T_ATUACAO` no Core 1 gerava bloqueio inter-núcleo na pilha lwIP (`tiT` no Core 0), levando `T_AT_TOT` a `4,023 ms` e `T_M6_INT` a `2,913 ms` (estourando o limite de `2,0 ms`). Ao desacoplar o envio do ACK para `T_TX_ACK` no Core 0 via fila não bloqueante (`g_filaAck`), os piores casos em nova bateria de 1.000 ciclos caíram drasticamente:

- $C_{\text{ATUACAO}} = \mathbf{0{,}113\text{ ms}}$ (`113 µs`, sendo `106 µs` até comutar `PIN_RELE`);
- $C_{\text{RX}} = \mathbf{0{,}458\text{ ms}}$ (`458 µs`);
- $B = \mathbf{0{,}030\text{ ms}}$ (`30 µs` conservador; a sobrecarga medida foi `585 - 458 - 106 = 21 µs`);
- $R_{\text{ATUACAO}} = 0{,}113 + 0{,}030 = \mathbf{0{,}143\text{ ms}} \le 1{,}0\text{ ms}$ (escalonável);
- $R_{\text{RX}} = 0{,}458 + 0{,}030 + \lceil 0{,}488/1{,}0 \rceil \cdot 0{,}113 = \mathbf{0{,}601\text{ ms}} \le 1{,}5\text{ ms}$ (escalonável);
- $U_{\text{Core 1}} = \frac{0{,}113 + 0{,}458}{1{,}0} = \mathbf{57{,}1\%} < 100\%$ no pico extremo de rajada (1 pacote/ms);
- Limite teórico $R_{\text{RX}} + R_{\text{ATUACAO}} = \mathbf{0{,}744\text{ ms}} \le 2{,}0\text{ ms}$, coerente com o máximo empírico real **`T_M6_INT = 0,585 ms`**!

---

## 8. Rastreamento Passo a Passo (do Boot ao Disparo de Proteção)

### 8.1 Fluxo A — O que acontece quando o ESP32 é ligado (`T01 → T03`)

1. **Antes da linha 1 (hardware)**: o resistor de *pull-down* de $10\text{ k}\Omega$ segura `GPIO25` em 0 V; o transistor está cortado; o relé está **aberto**.
2. **`setup()` inicia**:
   - `gpio_inicializar_fail_safe()` configura `GPIO25` como saída `LOW`, `PIN_TESTE = LOW`, LEDs apagados e `PIN_BTN_RESET` como `INPUT_PULLUP`.
   - `Serial.begin(115200)` abre o console USB e imprime o banner de boot com `idMU`, `idChave` e portas.
   - `fsm_inicializar(g_estado)` coloca `estadoOp = INICIALIZACAO`, `estadoChave = ABERTA`, `ultimaTransicao = "T01"`.
   - Cria `g_mutexEstado` (`xSemaphoreCreateMutex`) e `g_filaCmd` (`xQueueCreate`). Se qualquer um falhar → `entrar_erro_boot("rtos_sync")` (`T02`).
   - `wifi_iniciar_sta()` configura IP fixo, desativa *power save* (`WIFI_PS_NONE`) e tenta conectar por até 4 s piscando o LED azul. Se o roteador estiver desligado, **não trava** — apenas segue com `wifiConectado = false`.
   - `udp_iniciar_sockets()` abre o socket RX (`5006`) e os dois sockets TX broadcast (`5002`). Se falhar (ou no build `esp32dev_fault_t02`) → `entrar_erro_boot("udp_socket")` (`T02`).
   - `fsm_concluir_inicializacao(g_estado)` executa **`T03`**: `estadoOp = ABERTA`, `bloqueadaTrip = false`.
   - Cria as 3 tarefas fixadas nos núcleos (`T_ATUACAO` Core 1 prio 20, `T_RX` Core 1 prio 18, `T_SUP` Core 0 prio 5). Se falhar → `entrar_erro_boot("rtos_tasks")` (`T02`).
   - Chama `vTaskDelete(nullptr)`, encerrando `loopTask`.
3. **Regime permanente**: `T_SUP` emite imediatamente o 1º pacote `EST_CHAVE` (`ABERTA, bloqueadaTrip=false`) e passa a repetir a cada 1.000 ms; `T_RX` fica dormindo em `recvfrom()`; `T_ATUACAO` fica dormindo em `xQueueReceive()`.

### 8.2 Fluxo B — Chegada de um `TRIP (INICIO)` com a chave `FECHADA` (`T09`)

Acompanhe o caminho exato de um curto-circuito detectado pelo Módulo 2:

1. **Core 0 (`wifi` / `tiT`)**: o rádio Wi-Fi (sem *power save*) recebe o quadro com o datagrama UDP destinado à porta `5006`. A pilha lwIP entrega o payload ao socket `g_sockRx`.
2. **Core 1 (`T_RX`, prio 18)** acorda imediatamente do `recvfrom()`:
   - Captura `tRxUs = esp_timer_get_time()` e eleva `PIN_TESTE = HIGH`.
   - Confere `0 < n <= 512`.
   - Chama `protocol_decodificar_pacote()`: faz o parse no `StaticJsonDocument<1024>`, valida `tipo == "TRIP"` (ou `"100/20"`), `idMU == "MU-01"`, `idEvento` inteiro e `estado == "INICIO"`. Monta `EventoCmd{TRIP_INICIO, idEvento, 0, tRxUs}`.
   - Calcula `dtRxUs` e atualiza `wcetRxUs` sob `g_mutexEstado` (antes da fila, para não medir preempção).
   - Chama **`xQueueSendToFront(g_filaCmd, &ev, 0)`**.
3. **Preempção instantânea no Core 1**: como `T_ATUACAO` (prio 20 > 18) estava aguardando na fila, o FreeRTOS interrompe `T_RX` no ato e coloca `T_ATUACAO` para rodar.
4. **Core 1 (`T_ATUACAO`, prio 20)**:
   - Captura `tStartUs = esp_timer_get_time()` e adquire `g_mutexEstado`.
   - Chama `fsm_processar_evento()` → executa **`T09`**: `estadoOp = BLOQUEADA_TRIP`, `estadoChave = ABERTA`, `bloqueadaTrip = true`, `idEventoAtivo = ev.idEvento`, `logPendente = true`, retorna `res = {alterarRele=true, nivelReleHigh=false, enviarAck=true}`.
   - **Ação física prioritária**: chama `rele_escrever(false)` (`gpio_set_level(GPIO25, 0)`). Nesse instante, o transistor NPN corta e a chave recebe o comando físico de abertura!
   - Baixa `PIN_TESTE = LOW`.
   - Calcula `dtCritUs` (`T_AT_CRIT`) e `dtIntUs = tAtuadoUs - ev.tRxUs` (`T_M6_INT`) e atualiza os máximos.
   - Copia `snapEstado`, `snapBloq`, `snapIdReq`, `snapWifi` e **libera `g_mutexEstado`**.
   - **Fora do mutex**, chama `udp_enviar_est_chave(g_sockTxAck, ...)` enviando `{"tipo":"EST_CHAVE","idChave":"CH-01","estado":"ABERTA","bloqueadaTrip":true,...}` em broadcast na porta `5002`.
   - Atualiza `wcetAtuacaoTotalUs` (`T_AT_TOT`).
5. **Pacotes 2, 3, 4 e 5 da rajada (+1 ms cada)**: passam por `T_RX` → `T_ATUACAO`, caem na transição **`T10`** (em `BLOQUEADA_TRIP`), mantêm `PIN_RELE = LOW` e retornam `enviarAck = false` (absorvidos sem comutação duplicada e sem inundar a rede).
6. **Core 0 (`T_SUP`, prio 5, no próximo ciclo de 100 ms)**: apaga LED verde (`GPIO27`), acende LED vermelho fixo (`GPIO14`) e imprime `[FSM] tr=T09 op=BLOQUEADA_TRIP chave=ABERTA bloq=1 ...` na porta serial — **sem ter atrapalhado um único microssegundo do Core 1**.

---

## 9. Conexão entre Firmware e os Ensaios `T-01` a `T-10`

| Ensaio | O que valida | Como o firmware suporta |
| :---: | :--- | :--- |
| **T-01** | Boot *fail-safe* (5 resets) + estado `ERRO` (`T01`, `T02`, `T03`, `T13`, `T14`) | `gpio_inicializar_fail_safe()` + pull-down 10 kΩ; build `esp32dev_fault_t02` testa `T02`; comando serial `FAULT` testa `T13`; `REBOOT` testa `T14`. |
| **T-02** | 20 ciclos `FECHAR`/`ABRIR` + 10 reenvios idempotentes; ACK ≤ 10 ms | Transições `T04`, `T05`, `T07`, `T08` + `g_sockTxAck` dedicado em `T_ATUACAO`. |
| **T-03** | Rajada de 5x `TRIP (INICIO)` a 1 ms em `FECHADA` e em `ABERTA` | `xQueueSendToFront` + `T09` (ou `T06`) no 1º pacote + `T10` (`enviarAck=false`) absorvendo pacotes 2–5. |
| **T-04** | Intertravamento (10x `FECHAR` rejeitados, 5x `ABRIR`, `TRIP FIM` sem fechar sozinha, religamento M3) | `T11` (rejeita e manda ACK imediato com `bloqueadaTrip=true`), `T10` (`ABRIR` manda ACK), `T12` (vai para `ABERTA` sem fechar), `T04`. |
| **T-05** | Reset Local (botão com ruído `< 50 ms` + comando serial) | Debounce de 2x 100 ms em `PIN_BTN_RESET` + comando serial `RESET` em `T_SUP` → `EV_RESET_LOCAL` → `T12`. |
| **T-06** | 1.000 pacotes malformados + `MU-02`/`CH-02` intercalados com válidos | `rxBuf[513]`, `StaticJsonDocument<1024>`, validação estrita em `protocol.cpp`, contadores `desc` e `ign` visíveis em `STATS`. |
| **T-07** | Queda de Wi-Fi por 30 s em `FECHADA` e em `BLOQUEADA_TRIP` | Flag ortogonal `wifiConectado`, estado físico preservado, LED azul piscando, `esp_wifi_connect()` a cada 3 s na `T_SUP`, reaplica `WIFI_PS_NONE` ao voltar. |
| **T-08** | 1.000 ciclos `T04 → T09 → T12` + 10 min de supervisão + WCET/RTA | Comando `ZERO` antes do teste, `STATS` ao final para extrair `[WCET_US]` + `vTaskDelayUntil` garantindo batimento `1.000 ± 20 ms`. |
| **T-09** | 50 disparos `TRIP`, latência total < 10 ms no osciloscópio | Borda de descida em `PIN_RELE` (`GPIO25`) + pulso em `PIN_TESTE` (`GPIO26`) sem sincronizar relógios. |
| **T-10** | Integração M1 → M2 → M6 ≤ 32 ms no osciloscópio | Canal 1 no degrau de entrada do Módulo 1, Canal 2 em `PIN_RELE` (`GPIO25`) do Módulo 6. |

---

## 10. Banco de Perguntas Difíceis da Banca e Respostas Prontas

Use esta seção para treinar. Cada resposta foi escrita para ser falada em **20 a 45 segundos**, de forma objetiva e técnica.

### Arquitetura de Tempo Real e FreeRTOS

**1. Por que você usou FreeRTOS dual-core em vez de um superloop simples (`loop()`)?**
> Em um superloop sequencial, uma operação bloqueante ou lenta — como imprimir log na serial, gerenciar reconexão de Wi-Fi ou esperar debounce de botão — atrasaria diretamente a leitura e o acionamento de um `TRIP`. Fixando `T_RX` (prio 18) e `T_ATUACAO` (prio 20) exclusivamente no Core 1 e deixando a pilha Wi-Fi/lwIP e `T_SUP` (prio 5) no Core 0, isolamos fisicamente o caminho *hard real-time* das tarefas auxiliares e conseguimos provar escalonabilidade via RTA no Core 1.

**2. Por que `T_ATUACAO` tem prioridade maior (`20`) do que `T_RX` (`18`)?**
> Pelo critério *Deadline Monotonic* (menor prazo relativo implica maior prioridade): `T_ATUACAO` tem prazo $D = 1{,}0\text{ ms}$ e `T_RX` tem $D = 1{,}5\text{ ms}$. Na prática, quando chega o 1º pacote de uma rajada de 5 `TRIP`s (1 pacote a cada 1 ms), assim que `T_RX` coloca esse 1º pacote na fila, `T_ATUACAO` preempta imediatamente e abre o relé antes de `T_RX` gastar tempo decodificando o 2º pacote redundante.

**3. Por que o `loop()` está vazio e você chamou `vTaskDelete(nullptr)` no final do `setup()`?**
> No framework Arduino-ESP32, `setup()` e `loop()` rodam dentro de uma tarefa automática (`loopTask`, prioridade 1) fixada no Core 1. Como todas as nossas responsabilidades já estão nas três tarefas FreeRTOS explícitas, deletar `loopTask` libera 8 KB de stack e garante que absolutamente nenhuma tarefa estranha concorre pelo Core 1 com `T_ATUACAO` e `T_RX`.

**4. O que garante que não ocorra Inversão de Prioridade no acesso ao estado compartilhado?**
> O estado compartilhado `g_estado` é protegido por um `Mutex` do FreeRTOS (`xSemaphoreCreateMutex`), que implementa **Herança de Prioridade**: se `T_SUP` (prio 5) estiver dentro da seção crítica quando `T_ATUACAO` (prio 20) pedir o mutex, o escalonador eleva temporariamente `T_SUP` para prioridade 20 até ela liberar o recurso. Além disso, a seção crítica só faz cópias de poucos bytes em RAM — nunca envolve `sendto()`, serial ou Wi-Fi — mantendo o tempo de bloqueio $B$ na casa de dezenas de microssegundos.

**5. Por que você usou `vTaskDelayUntil` em vez de `vTaskDelay` na `T_SUP`?**
> `vTaskDelay(100)` soma 100 ms ao tempo que a tarefa demorou para executar, gerando deriva acumulativa (*drift*) que compromete a janela de `1.000 ± 20 ms` exigida pelo Módulo 3. Já `vTaskDelayUntil` agenda o próximo despertar em um instante absoluto fixo da grade de ticks, compensando automaticamente o tempo de execução de cada ciclo. Para reduzir ainda mais o jitter, o batimento `EST_CHAVE` é enviado logo no início do 10º ciclo, antes de logs ou checagem de Wi-Fi.

**6. Qual a diferença entre $C_i$ (WCET) e $R_i$ (Tempo de Resposta) na sua RTA?**
> $C_i$ é o pior tempo de computação da tarefa **executando sozinha** sem interrupções (medido empiricamente com `esp_timer_get_time()`). $R_i$ é o pior tempo **desde que a tarefa fica pronta até terminar**, incluindo o bloqueio por recursos compartilhados ($B_i$) e todas as preempções causadas por tarefas de maior prioridade no mesmo núcleo ($\sum \lceil R_i / T_j \rceil C_j$). O conjunto é escalonável quando $R_i \le D_i$ para todas as tarefas.

**7. Por que você mede `wcetRxUs` (`C_RX`) *antes* de chamar `xQueueSendToFront`?**
> Porque `T_ATUACAO` tem prioridade maior que `T_RX` (20 > 18) no mesmo núcleo. No instante em que `T_RX` deposita um item na fila, o FreeRTOS preempta `T_RX` e executa `T_ATUACAO` inteira antes de devolver a CPU a `T_RX`. Se medíssemos o tempo de `T_RX` *depois* do envio à fila, o número medido somaria $C_{\text{RX}} + C_{\text{ATUACAO}}$ — estaríamos contando `T_ATUACAO` duas vezes na equação da RTA!

---

### Memória, Rede e Protocolo

**8. Por que evitar alocação dinâmica (`malloc`/`String`/ArduinoJson v7) no Core 1?**
> Alocação dinâmica na heap tem tempo de execução não determinístico (depende da busca de blocos livres e de locks internos do alocador) e pode sofrer fragmentação após longa operação contínua, causando falha inesperada. Por isso, todos os buffers do caminho crítico são estáticos (`rxBuf[513]`, `txBufAck[256]`, `StaticJsonDocument<1024>` da ArduinoJson v6) e o pacote de saída usa `snprintf`.

**9. Por que você usou BSD Sockets (`lwip/sockets.h`) em vez de `WiFiUDP` do Arduino?**
> Por dois motivos de tempo real: primeiro, `WiFiUDP::parsePacket()` não bloqueia, exigindo *polling* com `vTaskDelay(1)`, o que introduz até 1 ms de jitter artificial (metade do orçamento interno de 2 ms); já `recvfrom()` bloqueia com 0% de CPU e acorda em microssegundos na chegada do datagrama. Segundo, a implementação de `WiFiUDP` no ESP32 aloca/desaloca buffer `cbuf` dinamicamente na heap por pacote, enquanto `recvfrom()` escreve direto no nosso buffer estático.

**10. Por que criar dois sockets UDP de transmissão (`g_sockTxAck` e `g_sockTxSup`) se ambos enviam para a porta 5002?**
> Porque `T_ATUACAO` roda no Core 1 e `T_SUP` roda no Core 0. Se ambos compartilhassem o mesmo descritor de socket lwIP concorrentemente, precisaríamos de outro mutex de rede (introduzindo contenção e possível atraso no Core 1 durante um envio do Core 0) ou arriscaríamos condição de corrida interna no socket. Dois descritores separados isolam completamente os dois núcleos.

**11. O enunciado falava em rede Ethernet, mas o protótipo usa Wi-Fi 2,4 GHz. Como você trata o não determinismo do Wi-Fi?**
> O uso de Wi-Fi 2,4 GHz em roteador dedicado na mesma sub-rede foi alinhado com o Módulo 1 e autorizado para o protótipo (e Ethernet cabeada W5500 está prevista como evolução na v1.2). Reconhecemos explicitamente no TR-06 que a camada de rádio não é estritamente determinística; por isso mitigamos ao máximo o atraso com roteador dedicado, IPv4 estático e `WiFi.setSleep(false)` + `esp_wifi_set_ps(WIFI_PS_NONE)` (eliminando pausas de 100 ms+ do *modem sleep*), separamos a parcela determinística interna ($T_{M6,\text{int}} \le 2\text{ ms}$) e validamos empiricamente a latência com o meio sem fio nos ensaios `T-09` (< 10 ms) e `T-10` (≤ 32 ms no osciloscópio).

**12. O que acontece se chegarem 50 comandos manuais do Módulo 3 e no meio deles chegar um `TRIP` do Módulo 2?**
> Três mecanismos protegem o `TRIP`: (1) `T_RX` insere `TRIP` com `xQueueSendToFront`, furando qualquer comando manual pendente na fila; (2) se a fila de 16 posições estiver completamente cheia, `T_RX` descarta o item mais antigo para garantir espaço ao `TRIP` — nunca descarta proteção; (3) assim que `T_ATUACAO` executa `T09` e entra em `BLOQUEADA_TRIP`, qualquer `CMD_CHAVE (FECHAR)` que ainda estivesse na fila cai em `T11` e é imediatamente rejeitado pelo intertravamento.

**13. Por que o buffer de recepção tem 513 bytes (`RX_BUF_MAX_BYTES + 1`) se o limite é 512?**
> Em sockets UDP, se você lê em um buffer de exatamente 512 bytes, um pacote maior (ex.: 700 bytes) é truncado silenciosamente para 512 bytes. Lendo até 513 bytes, qualquer pacote acima do limite retorna `n == 513 > 512`, permitindo que `T_RX` o identifique, descarte e contabilize em `totalDescartes` sem nem invocar o parser JSON.

**14. O que acontece se um pacote UDP do Módulo 2 ou 3 for malformado ou destinado a outro disjuntor (`MU-02`/`CH-02`)?**
> `protocol_decodificar_pacote()` valida rigorosamente tamanho, sintaxe JSON, existência e tipo estrito dos campos obrigatórios (inclusive rejeitando `bool` no lugar de inteiro). Pacotes malformados incrementam `totalDescartes`; pacotes válidos mas com `idMU != "MU-01"` ou `idChave != "CH-01"` incrementam `totalIgnorados`. Em ambos os casos o pacote nunca entra na fila de atuação e o dispositivo segue operando normalmente (validado com 1.000 pacotes no `T-06`).

---

### Máquina de Estados, Segurança e Hardware

**15. Por que `T09` comuta `PIN_RELE = LOW` antes de montar e enviar o pacote `EST_CHAVE`?**
> Porque o requisito *hard real-time* da cadeia de proteção é o **comando elétrico de abertura no relé**, não a notificação ao supervisório. Formatar e chamar `sendto()` na pilha de rede pode levar centenas de microssegundos a mais. Acionando `gpio_set_level(PIN_RELE, 0)` primeiro, protegemos o sistema elétrico imediatamente e enviamos a confirmação logo em seguida fora do mutex.

**16. Por que a queda de Wi-Fi não é um estado na máquina de estados?**
> Porque se "sem Wi-Fi" fosse um estado único, perderíamos a memória do estado anterior da chave (`ABERTA`, `FECHADA` ou `BLOQUEADA_TRIP`) — ou seríamos obrigados a abrir uma chave fechada só porque o roteador reiniciou, causando blecaute indevido. Modelando a conectividade como uma *flag* ortogonal (`wifiConectado`) supervisionada por `T_SUP`, o último estado físico do relé e o intertravamento ficam 100% preservados durante a queda de rede (`T-07`).

**17. Qual a diferença de comportamento entre a rajada do Módulo 2 e os reenvios do Módulo 3?**
> Ambos são tratados com **idempotência** (comandos absolutos, nunca "alternar"), mas diferem no ACK: na rajada de 3–5 pacotes `TRIP (INICIO)` do Módulo 2, o 1º pacote dispara `T09`/`T06` e envia um `EST_CHAVE`; os pacotes repetidos caem em `T10` com `enviarAck = false`, evitando inundar a rede com ACKs desnecessários. Já nos reenvios do Módulo 3 (`CMD_CHAVE`), cada tentativa pode significar que o ACK anterior se perdeu na rede; por isso `T05`, `T08`, `T10 (ABRIR)` e `T11 (FECHAR rejeitado)` sempre respondem imediatamente `EST_CHAVE` ecoando o `idRequisicao`.

**18. Por que `TRIP (FIM)` (ou o Reset Local) leva a `ABERTA` e não fecha a chave automaticamente?**
> Por segurança operacional de subestações: o encerramento da medição de falta (ou reset local) libera o bloqueio, mas a reenergização do alimentador deve ser uma decisão explícita e consciente do operador via `CMD_CHAVE (FECHAR)` no Módulo 3.

**19. Como você garante que o relé não dá um pulso falso fechando a chave no momento em que liga o ESP32?**
> Em duas camadas: no hardware, um resistor de *pull-down* de $10\text{ k}\Omega$ em `GPIO25` mantém a base do transistor NPN em 0 V durante todo o boot enquanto o pino está em alta impedância (e evitamos pinos de *strapping* do ESP32); no software, a primeira linha do `setup()` chama `gpio_inicializar_fail_safe()`, forçando `PIN_RELE = LOW` antes de qualquer outra inicialização. Isso é verificado visualmente no osciloscópio no ensaio `T-01`.

**20. O controle de estado é por variável local e não por contato auxiliar físico. Qual é a limitação disso e como evoluiria em um produto real?**
> A especificação da disciplina explicitamente autoriza controle por variável local (ou latch externo). A limitação honesta é que o firmware sabe o estado *comandado* ao relé, mas não detecta uma falha mecânica do componente (ex.: contatos soldados ou bobina rompida). Como evolução futura (v1.2 no TR-06), adicionaria um segundo conjunto de contatos auxiliares (52a/52b) lido por uma entrada digital isolada para cruzar "estado comandado × estado mecânico real" e transitar para `ERRO` em caso de divergência.

**21. Como você consegue medir a latência ponta a ponta (≤ 32 ms no `T-10`) sem sincronizar o relógio do ESP32 do Módulo 1 com o do Módulo 6?**
> Usando medição elétrica direta com um **osciloscópio de 2 canais**: o Canal 1 mede o degrau elétrico de entrada (início do curto simulado) no Módulo 1, e o Canal 2 mede a borda de descida de `PIN_RELE` (`GPIO25`) no Módulo 6. Como ambos os sinais estão no mesmo eixo de tempo físico do osciloscópio, a diferença entre as duas bordas é o tempo real ponta a ponta exato, sem depender de NTP, PTP ou qualquer sincronização de relógios.

---

## 11. Roteiro Sugerido para Apresentação (10–20 min)

Para uma apresentação limpa, objetiva e convincente:

1. **Contexto e Papel do Módulo 6 (~2 min)**
   - Posição na subestação digital: quem comanda (M2 proteção com prioridade absoluta, M3 IHM manual), o que aciona (relé tripolar 5 V) e o que publica (`EST_CHAVE` 103/1 em 1 s + ACK imediato).
   - Orçamento temporal: cadeia ≤ 32 ms, módulo < 10 ms, firmware interno ≤ 2 ms (desprezando tempo mecânico do relé).
2. **Hardware *Fail-Safe* e Máquina de Estados (~4 min)**
   - Mostrar o esquemático (driver NPN + 1N4007 + pull-down 10 kΩ em `GPIO25`, sem pinos de *strapping*).
   - Mostrar o diagrama da FSM (`T01`–`T14`) destacando os 4 pilares: início *fail-safe* (`ABERTA`), prioridade máxima do `TRIP` (`T09` abre relé antes do ACK), *lockout* (`T11` rejeita `FECHAR`), religamento estritamente manual (`T12 → ABERTA`) e Wi-Fi como *flag* ortogonal (`T-07`).
3. **Arquitetura FreeRTOS Dual-Core e Decisões de Tempo Real (~5 min)**
   - Mostrar o diagrama Core 0 vs. Core 1 (`T_ATUACAO` Prio 20, `T_RX` Prio 18, `T_SUP` Prio 5, `loopTask` removida).
   - Destacar as 4 decisões técnicas que garantem determinismo: zero heap no Core 1 (`StaticJsonDocument` + `rxBuf[513]` + `snprintf`), BSD sockets bloqueantes (sem polling/heap do `WiFiUDP`) + 2 sockets TX, `Mutex` com herança de prioridade e seção crítica mínima, `vTaskDelayUntil` na `T_SUP` e `WIFI_PS_NONE`.
4. **Resultados Medidos (WCET, RTA, Testes) + Demonstração ao Vivo (~5–7 min)**
   - Apresentar os números coletados no `T-08` (`[WCET_US]` em `STATS`), o recálculo da RTA ($R_i \le D_i$) e as capturas de osciloscópio (`T-09` e `T-10`).
   - Demonstrar ao vivo: boot seguro → `FECHAR` manual → `TRIP` abrindo imediatamente → tentativa de `FECHAR` bloqueada (`T11`) → `TRIP FIM` / Reset Local liberando para `ABERTA` → religamento manual + `STATS` na serial.
