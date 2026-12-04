# T-06 — Filtragem e robustez a pacotes inválidos e outros dispositivos

- **Veredito:** `FAIL`
- **Início:** `2026-12-03T19:22:18.480-03:00`
- **Término:** `2026-12-03T19:22:20.680-03:00`
- **Alvo UDP:** `192.168.100.50:5006` (escuta `0.0.0.0:5002`)
- **Dispositivo:** `idMU=MU-01` / `idChave=CH-01` (`tipo_trip=TRIP`)

> **Nota metodológica:** toda medição temporal coletada pelo simulador refere-se ao **RTT UDP até o recebimento de `EST_CHAVE`** na porta `5002` (ou ao espaçamento de envio da rajada). A latência elétrica unidirecional até `PIN_RELE` é validada no osciloscópio.

## Critérios de Validação (Pior Caso)

| Critério | Esperado | Observado | Status |
| :--- | :--- | :--- | :---: |
| Zero comutação/bloqueio indevido por pacotes inválidos ou MU-02/CH-02 | 0 comutações espúrias | 0 comutações espúrias | **PASS** |
| Disponibilidade em comandos válidos intercalados para CH-01 | 10/10 OK | 10/10 OK | **PASS** |
| Pior caso de RTT UDP nos comandos válidos intercalados | <= 10.0 ms | 16.836 ms | **FAIL** |

## Estatísticas Temporais (ms)

| Métrica | N | Mínimo | Mediana | p95 | **Máximo (Pior Caso)** | Média (info) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| RTT UDP até EST_CHAVE — checagens válidas (ms) | 10 | 6.695 | 9.657 | 16.836 | **16.836** | 10.937 |

## Contadores

- **total_invalidos_enviados:** `1000`
- **checagens_validas_ok:** `10`
- **comutacoes_indevidas:** `0`
- **categoria_acao_desconhecida:** `100`
- **categoria_campos_ausentes_cmd:** `100`
- **categoria_campos_ausentes_trip:** `100`
- **categoria_cmd_outra_chave:** `100`
- **categoria_json_truncado:** `100`
- **categoria_payload_acima_512b:** `100`
- **categoria_tipo_desconhecido:** `100`
- **categoria_tipos_errados:** `100`
- **categoria_trip_outra_mu:** `100`
- **categoria_utf8_invalido:** `100`

## Observações

- Conferir no log serial (T_SUP) do ESP32 o contador de descartes após o ensaio.
