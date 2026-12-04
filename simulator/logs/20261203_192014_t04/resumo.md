# T-04 — Intertravamento e religamento manual

- **Veredito:** `FAIL`
- **Início:** `2026-12-03T19:20:12.557-03:00`
- **Término:** `2026-12-03T19:20:14.780-03:00`
- **Alvo UDP:** `192.168.100.50:5006` (escuta `0.0.0.0:5002`)
- **Dispositivo:** `idMU=MU-01` / `idChave=CH-01` (`tipo_trip=TRIP`)

> **Nota metodológica:** toda medição temporal coletada pelo simulador refere-se ao **RTT UDP até o recebimento de `EST_CHAVE`** na porta `5002` (ou ao espaçamento de envio da rajada). A latência elétrica unidirecional até `PIN_RELE` é validada no osciloscópio.

## Critérios de Validação (Pior Caso)

| Critério | Esperado | Observado | Status |
| :--- | :--- | :--- | :---: |
| Entrada em BLOQUEADA_TRIP (T09) | ABERTA + bloqueadaTrip=true | OK | **PASS** |
| Rejeição de FECHAR em bloqueio (T11) | 0 fechamentos / 0 falhas em 10 comandos | 0 fechamentos, 0 falhas de ACK | **PASS** |
| Idempotência de ABRIR em bloqueio (T10) | 0 falhas em 5 comandos | 0 falhas | **PASS** |
| Saída via TRIP (FIM) sem fechamento automático (T12) | ABERTA + bloqueadaTrip=false mantida após 1,5 s | liberou=True, permaneceu_aberta=True | **PASS** |
| Religamento manual posterior via M3 (T04) | FECHADA + bloqueadaTrip=false | OK | **PASS** |
| Pior caso de RTT UDP até EST_CHAVE (ACK) | <= 10.0 ms | 50.223 ms | **FAIL** |

## Estatísticas Temporais (ms)

| Métrica | N | Mínimo | Mediana | p95 | **Máximo (Pior Caso)** | Média (info) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| RTT UDP até EST_CHAVE — ACKs M3 (ms) | 16 | 6.530 | 9.244 | 50.223 | **50.223** | 13.948 |

## Contadores

- **fechar_rejeitados:** `10`
- **fechamentos_indevidos:** `0`
- **abrir_em_bloqueio:** `5`
