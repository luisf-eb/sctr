# T-02 — Manobra manual (Módulo 3) e idempotência

- **Veredito:** `FAIL`
- **Início:** `2026-12-03T19:51:58.608-03:00`
- **Término:** `2026-12-03T19:52:03.595-03:00`
- **Alvo UDP:** `192.168.100.50:5006` (escuta `0.0.0.0:5002`)
- **Dispositivo:** `idMU=MU-01` / `idChave=CH-01` (`tipo_trip=TRIP`)

> **Nota metodológica:** toda medição temporal coletada pelo simulador refere-se ao **RTT UDP até o recebimento de `EST_CHAVE`** na porta `5002` (ou ao espaçamento de envio da rajada). A latência elétrica unidirecional até `PIN_RELE` é validada no osciloscópio.

## Critérios de Validação (Pior Caso)

| Critério | Esperado | Observado | Status |
| :--- | :--- | :--- | :---: |
| Transições corretas em manobras alternadas (T04/T07) | 0 falhas | 0 falhas em 40 comandos | **PASS** |
| Idempotência em reenvios do mesmo idRequisicao (T05) | 0 falhas | 0 falhas em 10 reenvios | **PASS** |
| Pior caso de RTT UDP até EST_CHAVE (ACK) | <= 10.0 ms | 130.955 ms | **FAIL** |

## Estatísticas Temporais (ms)

| Métrica | N | Mínimo | Mediana | p95 | **Máximo (Pior Caso)** | Média (info) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| RTT UDP até EST_CHAVE — manobras (ms) | 40 | 5.071 | 22.005 | 96.872 | **107.166** | 34.767 |
| RTT UDP até EST_CHAVE — reenvios idempotentes (ms) | 10 | 12.422 | 50.065 | 130.955 | **130.955** | 56.192 |
| RTT UDP até EST_CHAVE — consolidado (ms) | 50 | 5.071 | 25.337 | 98.586 | **130.955** | 39.052 |

## Contadores

- **manobras_enviadas:** `40`
- **reenvios_duplicados_enviados:** `10`
- **falhas_totais:** `0`
