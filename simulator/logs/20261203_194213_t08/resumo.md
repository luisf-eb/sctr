# T-08 — WCET empírico, RTA e periodicidade

- **Veredito:** `FAIL`
- **Início:** `2026-12-03T19:31:22.517-03:00`
- **Término:** `2026-12-03T19:42:13.256-03:00`
- **Alvo UDP:** `192.168.100.50:5006` (escuta `0.0.0.0:5002`)
- **Dispositivo:** `idMU=MU-01` / `idChave=CH-01` (`tipo_trip=TRIP`)

> **Nota metodológica:** toda medição temporal coletada pelo simulador refere-se ao **RTT UDP até o recebimento de `EST_CHAVE`** na porta `5002` (ou ao espaçamento de envio da rajada). A latência elétrica unidirecional até `PIN_RELE` é validada no osciloscópio.

## Critérios de Validação (Pior Caso)

| Critério | Esperado | Observado | Status |
| :--- | :--- | :--- | :---: |
| Ciclos completos T04 -> T09 -> T12 sem falhas | 1000/1000 ciclos (0 falhas) | 1000/1000 OK (0 falhas) | **PASS** |
| Periodicidade do Batimento (EST_CHAVE) | [980, 1020] ms em 100% dos intervalos | n=594, min=964.00 ms, max=2013.44 ms | **FAIL** |

## Estatísticas Temporais (ms)

| Métrica | N | Mínimo | Mediana | p95 | **Máximo (Pior Caso)** | Média (info) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| RTT UDP até EST_CHAVE — CMD FECHAR (ms) | 1000 | 5.177 | 8.715 | 19.747 | **35.554** | 10.496 |
| RTT UDP até EST_CHAVE — TRIP INICIO (ms) | 1000 | 5.502 | 9.669 | 17.151 | **46.935** | 10.482 |
| RTT UDP até EST_CHAVE — TRIP FIM (ms) | 1000 | 4.529 | 7.590 | 16.913 | **46.875** | 8.843 |
| Intervalo real entre pacotes da rajada (ms) | 4000 | 0.027 | 1.000 | 1.002 | **4.231** | 1.006 |
| Delta de batimento EST_CHAVE (ms) | 594 | 963.998 | 999.959 | 1009.699 | **2013.441** | 1008.385 |

## Contadores

- **ciclos_concluidos:** `1000`
- **ciclos_previstos:** `1000`
- **falhas_ciclos:** `0`
- **deltas_batimento:** `594`
- **interrompido:** `False`

## Observações

- Coletar na serial (UART0) do ESP32 os máximos de esp_timer_get_time() (T_RX, T_ATUACAO, T_SUP) para recalcular a RTA na Seção 3.5 do TR-06 v1.1.
