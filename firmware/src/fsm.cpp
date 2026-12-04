#include "fsm.h"

#include <string.h>

void fsm_inicializar(EstadoCompartilhado& st) {
  memset(&st, 0, sizeof(st));
  st.estadoOp = EstadoOperacional::INICIALIZACAO;
  st.estadoChave = EstadoFisico::ABERTA;
  st.bloqueadaTrip = false;
  st.ultimaTransicao = "T01";
}

void fsm_concluir_inicializacao(EstadoCompartilhado& st) {
  st.estadoOp = EstadoOperacional::ABERTA;
  st.estadoChave = EstadoFisico::ABERTA;
  st.bloqueadaTrip = false;
  st.ultimaTransicao = "T03";
  st.logPendente = true;
  st.metricas.totalTransicoes++;
}

void fsm_entrar_erro(EstadoCompartilhado& st, const char* causa, bool naInicializacao) {
  st.estadoOp = EstadoOperacional::ERRO;
  st.estadoChave = EstadoFisico::ABERTA;
  st.bloqueadaTrip = false;
  st.ultimaTransicao = naInicializacao ? "T02" : "T13";
  st.causaErro = causa;
  st.logPendente = true;
  st.metricas.totalTransicoes++;
}

ResultadoFsm fsm_processar_evento(EstadoCompartilhado& st, const EventoCmd& ev) {
  ResultadoFsm res = {false, false, false, false, nullptr};

  // Em INICIALIZACAO ou ERRO, nenhum comando operacional é aceito (Tabela 6 do TR-06).
  if (st.estadoOp == EstadoOperacional::INICIALIZACAO ||
      st.estadoOp == EstadoOperacional::ERRO) {
    return res;
  }

  // T13: falha crítica interna a partir de qualquer subestado de OPERACAO.
  if (ev.tipo == TipoEvento::FALHA_CRITICA) {
    fsm_entrar_erro(st, "falha_interna", false);
    res.alterarRele = true;
    res.nivelReleHigh = false;
    res.enviarAck = false;
    res.houveEventoRelevante = true;
    res.idTransicao = "T13";
    return res;
  }

  switch (st.estadoOp) {
    case EstadoOperacional::ABERTA:
      switch (ev.tipo) {
        case TipoEvento::CMD_FECHAR:  // T04: ABERTA -> FECHADA
          st.estadoOp = EstadoOperacional::FECHADA;
          st.estadoChave = EstadoFisico::FECHADA;
          st.ultimoIdReq = ev.idRequisicao;
          st.ultimaTransicao = "T04";
          st.logPendente = true;
          st.metricas.totalCmds++;
          st.metricas.totalTransicoes++;
          res = {true, true, true, true, "T04"};
          break;

        case TipoEvento::CMD_ABRIR:  // T05: ABERTA -> ABERTA (idempotente)
          st.estadoChave = EstadoFisico::ABERTA;
          st.ultimoIdReq = ev.idRequisicao;
          st.ultimaTransicao = "T05";
          st.metricas.totalCmds++;
          res = {true, false, true, false, "T05"};
          break;

        case TipoEvento::TRIP_INICIO:  // T06: ABERTA -> BLOQUEADA_TRIP
          st.estadoOp = EstadoOperacional::BLOQUEADA_TRIP;
          st.estadoChave = EstadoFisico::ABERTA;
          st.bloqueadaTrip = true;
          st.idEventoAtivo = ev.idEvento;
          st.ultimaTransicao = "T06";
          st.logPendente = true;
          st.metricas.totalTrips++;
          st.metricas.totalTransicoes++;
          res = {true, false, true, true, "T06"};
          break;

        default:
          // TRIP_FIM e RESET_LOCAL são ignorados em ABERTA.
          break;
      }
      break;

    case EstadoOperacional::FECHADA:
      switch (ev.tipo) {
        case TipoEvento::TRIP_INICIO:  // T09: FECHADA -> BLOQUEADA_TRIP (caminho crítico)
          st.estadoOp = EstadoOperacional::BLOQUEADA_TRIP;
          st.estadoChave = EstadoFisico::ABERTA;
          st.bloqueadaTrip = true;
          st.idEventoAtivo = ev.idEvento;
          st.ultimaTransicao = "T09";
          st.logPendente = true;
          st.metricas.totalTrips++;
          st.metricas.totalTransicoes++;
          res = {true, false, true, true, "T09"};
          break;

        case TipoEvento::CMD_ABRIR:  // T07: FECHADA -> ABERTA
          st.estadoOp = EstadoOperacional::ABERTA;
          st.estadoChave = EstadoFisico::ABERTA;
          st.ultimoIdReq = ev.idRequisicao;
          st.ultimaTransicao = "T07";
          st.logPendente = true;
          st.metricas.totalCmds++;
          st.metricas.totalTransicoes++;
          res = {true, false, true, true, "T07"};
          break;

        case TipoEvento::CMD_FECHAR:  // T08: FECHADA -> FECHADA (idempotente)
          st.estadoChave = EstadoFisico::FECHADA;
          st.ultimoIdReq = ev.idRequisicao;
          st.ultimaTransicao = "T08";
          st.metricas.totalCmds++;
          res = {true, true, true, false, "T08"};
          break;

        default:
          // TRIP_FIM e RESET_LOCAL são ignorados em FECHADA.
          break;
      }
      break;

    case EstadoOperacional::BLOQUEADA_TRIP:
      switch (ev.tipo) {
        case TipoEvento::TRIP_INICIO:  // T10: rajada repetida do Módulo 2 (sem ACK redundante)
          st.estadoChave = EstadoFisico::ABERTA;
          st.bloqueadaTrip = true;
          st.idEventoAtivo = ev.idEvento;
          st.metricas.totalTrips++;
          res = {true, false, false, false, "T10"};
          break;

        case TipoEvento::CMD_ABRIR:  // T10: ABRIR do Módulo 3 em bloqueio (responde ACK)
          st.estadoChave = EstadoFisico::ABERTA;
          st.bloqueadaTrip = true;
          st.ultimoIdReq = ev.idRequisicao;
          st.metricas.totalCmds++;
          res = {true, false, true, false, "T10"};
          break;

        case TipoEvento::CMD_FECHAR:  // T11: rejeitado por intertravamento (lockout)
          st.estadoChave = EstadoFisico::ABERTA;
          st.bloqueadaTrip = true;
          st.ultimoIdReq = ev.idRequisicao;
          st.ultimaTransicao = "T11";
          st.logPendente = true;
          st.metricas.totalCmds++;
          st.metricas.totalRejeicoes++;
          res = {true, false, true, true, "T11"};
          break;

        case TipoEvento::TRIP_FIM:
        case TipoEvento::RESET_LOCAL:  // T12: libera bloqueio para ABERTA (não fecha sozinha)
          st.estadoOp = EstadoOperacional::ABERTA;
          st.estadoChave = EstadoFisico::ABERTA;
          st.bloqueadaTrip = false;
          st.ultimaTransicao = "T12";
          st.logPendente = true;
          st.metricas.totalTransicoes++;
          res = {true, false, true, true, "T12"};
          break;

        default:
          break;
      }
      break;

    default:
      break;
  }

  return res;
}
