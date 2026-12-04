# Firmware — Módulo 6 (Dispositivo Atuador)

Firmware de tempo real para o **ESP-WROOM-32 (ESP32 DevKit V1)** conforme especificação em `relatorio/TR-06_Modulo6.tex`.

## Arquitetura resumida

- **Core 1 (Hard Real-Time — *Deadline Monotonic*):**
  - `T_ATUACAO` (prio 20): consome a fila de eventos, executa a Máquina de Estados (`T01`–`T14`), aciona `PIN_RELE` (`GPIO25`) via `gpio_set_level()` e enfileira de forma não bloqueante o pedido de confirmação em `g_filaAck` (zero chamadas de rede no Core 1).
  - `T_RX` (prio 18): bloqueia em `recvfrom()` (BSD socket lwIP, UDP porta `5006`), valida JSON em `StaticJsonDocument<1024>` (zero alocação dinâmica), filtra `idMU`/`idChave` e enfileira (`xQueueSendToFront` para `TRIP`, `xQueueSendToBack` para `CMD_CHAVE`).
- **Core 0 (Soft Real-Time):**
  - Pilha Wi-Fi / lwIP (STA 2,4 GHz, IPv4 estático, `WIFI_PS_NONE`).
  - `T_TX_ACK` (prio 15): consome `g_filaAck` e despacha imediatamente `EST_CHAVE` (`103/1`) via `sendto()` sem bloquear o Core 1.
  - `T_SUP` (prio 5, `vTaskDelayUntil` de `100 ms`): envia batimento `EST_CHAVE` a cada `1.000 ms` (`1000 ± 20 ms`), supervisiona reconexão Wi-Fi sem alterar o estado físico da chave, atualiza LEDs, lê botão de Reset local (`GPIO32`, debounce ≥ 50 ms) e atende comandos seriais.

## Estrutura de arquivos

```text
firmware/
├── platformio.ini                 # Ambientes esp32dev e esp32dev_fault_t02
├── include/
│   ├── config.h                   # Pinos, portas UDP, prioridades DM e constantes
│   ├── config_local.example.h     # Modelo versionado de Wi-Fi, IP estático e IDs
│   ├── config_local.h             # (ignorado no Git) Credenciais locais reais
│   ├── types.h                    # Enums e structs de estado, eventos e métricas RT
│   ├── fsm.h                      # Interface da Máquina de Estados
│   └── protocol.h                 # Parser estático (TRIP/CMD_CHAVE) e formatador EST_CHAVE
└── src/
    ├── fsm.cpp                    # Transições T01–T14
    ├── protocol.cpp               # Decodificação zero-alloc (ArduinoJson v6) + snprintf
    └── main.cpp                   # Hardware, Wi-Fi, sockets BSD lwIP e tarefas FreeRTOS
```

## Configuração e gravação (PlatformIO IDE no VS Code)

1. Copie o modelo de configuração local e edite SSID, senha e IP estático da sua rede:
   ```powershell
   Copy-Item include\config_local.example.h include\config_local.h
   ```
   *(Se `config_local.h` não existir, o projeto compila normalmente usando `config_local.example.h` e exibe um aviso na serial.)*
2. Abra a pasta `Src/firmware` no VS Code (ou use a barra inferior do PlatformIO IDE):
   - **Build:** `pio run -e esp32dev`
   - **Upload (USB):** `pio run -e esp32dev -t upload`
   - **Monitor serial (115200 baud):** `pio device monitor`
3. Para exercitar a transição `T02` (`INICIALIZACAO -> ERRO`) no ensaio `T-01`, grave o ambiente auxiliar:
   ```powershell
   pio run -e esp32dev_fault_t02 -t upload
   ```

## Comandos seriais (`115200 baud`, terminados em Enter)

| Comando | Função |
| :--- | :--- |
| `STATS` (ou `S`) | Exibe estado operacional/físico, IP/broadcast, contadores (`trips`, `cmds`, `rej`, `desc`, `ign`, `hb`) e WCETs máximos em µs (`T_RX`, `T_AT_CRIT`, `T_AT_TOT`, `T_M6_INT`, `T_SUP`). |
| `RESET` (ou `R`) | Executa Reset local de bloqueio (`T12`: `BLOQUEADA_TRIP -> ABERTA`, sem fechar o relé) — útil para validar `T-05` sem botão físico. |
| `ZERO` (ou `Z`) | Zera os máximos de WCET antes de iniciar o ensaio `T-08`. |
| `FAULT` | Injeta falha crítica interna (`T13 -> ERRO`, força `PIN_RELE = LOW` e pisca LED vermelho em 200 ms) — útil para `T-01`. |
| `REBOOT` | Reinicia o ESP32 (`T14`: `ERRO -> INICIALIZACAO`). |
| `HELP` (ou `?`) | Lista os comandos disponíveis. |

## Validação com o simulador Python (`../simulator`)

1. Em `Src/simulator/config.local.json`, defina `rede.ip_destino` com o mesmo IP estático configurado em `include/config_local.h`.
2. Com o ESP-WROOM-32 conectado via USB e na mesma sub-rede Wi-Fi do PC, execute a partir de `Src/simulator/`:
   ```powershell
   uv run sim interactive
   uv run sim t02
   uv run sim t03
   uv run sim t04
   uv run sim t05            # durante a espera, envie RESET na serial do ESP32
   uv run sim t06
   uv run sim t08            # antes, envie ZERO na serial; ao final, envie STATS
   ```
