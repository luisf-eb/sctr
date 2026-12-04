# T-05 — Reset local de bloqueio

- **Veredito:** `FAIL`
- **Início:** `2026-12-03T19:28:27.894-03:00`
- **Término:** `2026-12-03T19:29:27.933-03:00`
- **Alvo UDP:** `192.168.100.50:5006` (escuta `0.0.0.0:5002`)
- **Dispositivo:** `idMU=MU-01` / `idChave=CH-01` (`tipo_trip=TRIP`)

> **Nota metodológica:** toda medição temporal coletada pelo simulador refere-se ao **RTT UDP até o recebimento de `EST_CHAVE`** na porta `5002` (ou ao espaçamento de envio da rajada). A latência elétrica unidirecional até `PIN_RELE` é validada no osciloscópio.

## Critérios de Validação (Pior Caso)

| Critério | Esperado | Observado | Status |
| :--- | :--- | :--- | :---: |
| Entrada em BLOQUEADA_TRIP | bloqueadaTrip=true | OK | **PASS** |
| Saída segura via Reset local para ABERTA (T12) | ABERTA + bloqueadaTrip=false sem fechar relé | Timeout de 60 s aguardando Reset local | **FAIL** |
| Religamento manual funcional após Reset local | FECHADA confirmada via M3 | falhou ou não executado | **FAIL** |

## Observações

- Repita o procedimento para o comando serial e toques de ruído (< 50 ms) na bancada.
