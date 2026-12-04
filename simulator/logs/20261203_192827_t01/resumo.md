# T-01 — Inicialização segura (fail-safe) e hardware

- **Veredito:** `PASS`
- **Início:** `2026-12-03T19:28:04.640-03:00`
- **Término:** `2026-12-03T19:28:27.567-03:00`
- **Alvo UDP:** `192.168.100.50:5006` (escuta `0.0.0.0:5002`)
- **Dispositivo:** `idMU=MU-01` / `idChave=CH-01` (`tipo_trip=TRIP`)

> **Nota metodológica:** toda medição temporal coletada pelo simulador refere-se ao **RTT UDP até o recebimento de `EST_CHAVE`** na porta `5002` (ou ao espaçamento de envio da rajada). A latência elétrica unidirecional até `PIN_RELE` é validada no osciloscópio.

## Critérios de Validação (Pior Caso)

| Critério | Esperado | Observado | Status |
| :--- | :--- | :--- | :---: |
| Inicialização fail-safe em ABERTA nos resets | 5/5 resets em ABERTA | 5/5 | **PASS** |
| Periodicidade do Batimento (EST_CHAVE) | [980, 1020] ms em 100% dos intervalos | n=14, min=992.10 ms, max=1008.57 ms | **PASS** |

## Estatísticas Temporais (ms)

| Métrica | N | Mínimo | Mediana | p95 | **Máximo (Pior Caso)** | Média (info) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Delta de batimento EST_CHAVE (ms) | 14 | 992.101 | 1000.128 | 1008.568 | **1008.568** | 999.967 |

## Contadores

- **resets_validados:** `5`
- **resets_previstos:** `5`
- **batimentos_recebidos:** `15`

## Observações

- Confirmar no osciloscópio ausência de pulsos espúrios em PIN_RELE no boot.
- Para exercitar ERRO (T02/T13/T14), utilizar build de firmware com injeção de falha.
