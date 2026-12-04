# T-03 — Disparo de proteção (TRIP) em rajada

- **Veredito:** `PASS`
- **Início:** `2026-12-03T19:20:11.966-03:00`
- **Término:** `2026-12-03T19:20:12.326-03:00`
- **Alvo UDP:** `192.168.100.50:5006` (escuta `0.0.0.0:5002`)
- **Dispositivo:** `idMU=MU-01` / `idChave=CH-01` (`tipo_trip=TRIP`)

> **Nota metodológica:** toda medição temporal coletada pelo simulador refere-se ao **RTT UDP até o recebimento de `EST_CHAVE`** na porta `5002` (ou ao espaçamento de envio da rajada). A latência elétrica unidirecional até `PIN_RELE` é validada no osciloscópio.

## Critérios de Validação (Pior Caso)

| Critério | Esperado | Observado | Status |
| :--- | :--- | :--- | :---: |
| Rajada 5x TRIP (INICIO) em FECHADA->BLOQUEADA_TRIP (T09) | ABERTA + bloqueadaTrip=true sem fechamento espúrio | estado=ABERTA, bloqueadaTrip=True, rtt=12.166 ms, pacotes_rx=1 | **PASS** |
| Liberação TRIP (FIM) após FECHADA->BLOQUEADA_TRIP (T09) | ABERTA + bloqueadaTrip=false | estado=ABERTA, bloqueadaTrip=False | **PASS** |
| Rajada 5x TRIP (INICIO) em ABERTA->BLOQUEADA_TRIP (T06) | ABERTA + bloqueadaTrip=true sem fechamento espúrio | estado=ABERTA, bloqueadaTrip=True, rtt=36.124 ms, pacotes_rx=1 | **PASS** |
| Liberação TRIP (FIM) após ABERTA->BLOQUEADA_TRIP (T06) | ABERTA + bloqueadaTrip=false | estado=ABERTA, bloqueadaTrip=False | **PASS** |

## Estatísticas Temporais (ms)

| Métrica | N | Mínimo | Mediana | p95 | **Máximo (Pior Caso)** | Média (info) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| RTT UDP até EST_CHAVE — TRIP INICIO (ms) | 2 | 12.166 | 24.145 | 36.124 | **36.124** | 24.145 |
| Intervalo real entre pacotes da rajada (ms) | 8 | 0.978 | 1.000 | 1.024 | **1.024** | 1.000 |

## Contadores

- **pacotes_por_rajada:** `5`
- **intervalo_alvo_ms:** `1.0`
