# T-08 — WCET empírico, RTA e periodicidade

- **Veredito:** `FAIL`
- **Início:** `2026-12-03T19:46:35.207-03:00`
- **Término:** `2026-12-03T19:47:34.004-03:00`
- **Alvo UDP:** `192.168.100.50:5006` (escuta `0.0.0.0:5002`)
- **Dispositivo:** `idMU=MU-01` / `idChave=CH-01` (`tipo_trip=TRIP`)

> **Nota metodológica:** toda medição temporal coletada pelo simulador refere-se ao **RTT UDP até o recebimento de `EST_CHAVE`** na porta `5002` (ou ao espaçamento de envio da rajada). A latência elétrica unidirecional até `PIN_RELE` é validada no osciloscópio.

## Critérios de Validação (Pior Caso)

| Critério | Esperado | Observado | Status |
| :--- | :--- | :--- | :---: |
| Ciclos completos T04 -> T09 -> T12 sem falhas | 1000/1000 ciclos (0 falhas) | 990/1000 OK (10 falhas) | **FAIL** |

## Estatísticas Temporais (ms)

| Métrica | N | Mínimo | Mediana | p95 | **Máximo (Pior Caso)** | Média (info) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| RTT UDP até EST_CHAVE — CMD FECHAR (ms) | 1000 | 5.469 | 10.300 | 22.345 | **110.597** | 12.435 |
| RTT UDP até EST_CHAVE — TRIP INICIO (ms) | 997 | 5.766 | 10.303 | 21.805 | **100.590** | 12.638 |
| RTT UDP até EST_CHAVE — TRIP FIM (ms) | 992 | 5.173 | 7.136 | 17.962 | **160.509** | 9.202 |
| Intervalo real entre pacotes da rajada (ms) | 4000 | 0.684 | 1.000 | 1.001 | **1.354** | 1.000 |
| Delta de batimento EST_CHAVE (ms) | 0 | - | - | - | **-** | - |

## Contadores

- **ciclos_concluidos:** `1000`
- **ciclos_previstos:** `1000`
- **falhas_ciclos:** `10`
- **deltas_batimento:** `0`
- **interrompido:** `False`

## Observações

- Coletar na serial (UART0) do ESP32 os máximos de esp_timer_get_time() (T_RX, T_ATUACAO, T_SUP) para recalcular a RTA na Seção 3.5 do TR-06 v1.1.
