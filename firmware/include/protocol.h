#pragma once

#include <stddef.h>
#include <stdint.h>

#include "types.h"

enum class ResultadoParse : uint8_t {
  VALIDO = 0,
  OUTRO_DISPOSITIVO,
  INVALIDO,
};

// Decodifica e valida pacotes TRIP (101/1 ou 100/20) e CMD_CHAVE (103/2) em memória estática.
// Deve ser chamada apenas por T_RX (Core 1), pois reutiliza documento JSON estático.
ResultadoParse protocol_decodificar_pacote(
    const uint8_t* dados,
    size_t len,
    int64_t tRxUs,
    EventoCmd& outEv);

// Formata o pacote EST_CHAVE (103/1) em buffer estático sem alocação dinâmica.
// Retorna o número de bytes escritos (sem terminador NUL), ou -1 em caso de erro.
int protocol_formatar_est_chave(
    char* buf,
    size_t bufSize,
    EstadoFisico estadoChave,
    bool bloqueadaTrip,
    uint32_t ultimoIdReq,
    uint32_t timestampMs);
