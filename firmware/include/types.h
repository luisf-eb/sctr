#pragma once

#include <stdint.h>

enum class EstadoOperacional : uint8_t {
  INICIALIZACAO = 0,
  ABERTA,
  FECHADA,
  BLOQUEADA_TRIP,
  ERRO,
};

enum class EstadoFisico : uint8_t {
  ABERTA = 0,
  FECHADA = 1,
};

enum class TipoEvento : uint8_t {
  TRIP_INICIO = 0,
  TRIP_FIM,
  CMD_ABRIR,
  CMD_FECHAR,
  RESET_LOCAL,
  FALHA_CRITICA,
};

struct EventoCmd {
  TipoEvento tipo;
  uint32_t idEvento;
  uint32_t idRequisicao;
  int64_t tRxUs;  // esp_timer_get_time() na chegada em T_RX (0 para eventos locais)
};

struct MetricasRT {
  uint32_t wcetRxUs;           // Pior caso de parse/triagem em T_RX (antes da fila)
  uint32_t wcetAtuacaoCritUs;  // Pior caso em T_ATUACAO até comutar PIN_RELE
  uint32_t wcetAtuacaoTotalUs; // Pior caso total de T_ATUACAO incluindo ACK UDP (para RTA)
  uint32_t wcetIntTotalUs;     // Pior caso interno (T_RX -> PIN_RELE, meta <= 2.000 us)
  uint32_t wcetSupUs;          // Pior caso de um ciclo de T_SUP
  uint32_t totalTrips;
  uint32_t totalCmds;
  uint32_t totalRejeicoes;
  uint32_t totalDescartes;
  uint32_t totalIgnorados;
  uint32_t totalTransicoes;
  uint32_t totalHeartbeats;
};

struct EstadoCompartilhado {
  EstadoOperacional estadoOp;
  EstadoFisico estadoChave;
  bool bloqueadaTrip;
  uint32_t ultimoIdReq;
  uint32_t idEventoAtivo;
  bool wifiConectado;
  MetricasRT metricas;
  const char* ultimaTransicao;
  const char* causaErro;
  bool logPendente;
};

struct ResultadoFsm {
  bool alterarRele;
  bool nivelReleHigh;
  bool enviarAck;
  bool houveEventoRelevante;
  const char* idTransicao;
};

inline const char* nome_estado_operacional(EstadoOperacional st) {
  switch (st) {
    case EstadoOperacional::INICIALIZACAO:  return "INICIALIZACAO";
    case EstadoOperacional::ABERTA:         return "ABERTA";
    case EstadoOperacional::FECHADA:        return "FECHADA";
    case EstadoOperacional::BLOQUEADA_TRIP: return "BLOQUEADA_TRIP";
    case EstadoOperacional::ERRO:           return "ERRO";
  }
  return "DESCONHECIDO";
}

inline const char* nome_estado_fisico(EstadoFisico st) {
  return (st == EstadoFisico::FECHADA) ? "FECHADA" : "ABERTA";
}
