#pragma once

#include "types.h"

// Inicializa o estado compartilhado no estado INICIALIZACAO (T01, fail-safe ABERTA).
void fsm_inicializar(EstadoCompartilhado& st);

// Executa T03 (INICIALIZACAO -> ABERTA) após recursos RTOS e sockets prontos.
void fsm_concluir_inicializacao(EstadoCompartilhado& st);

// Executa T02 (na inicialização) ou T13 (em operação) entrando em ERRO (fail-safe ABERTA).
void fsm_entrar_erro(EstadoCompartilhado& st, const char* causa, bool naInicializacao);

// Processa um evento da fila na máquina de estados (T04 a T13).
// Deve ser chamada apenas por T_ATUACAO com o mutex de estado adquirido.
ResultadoFsm fsm_processar_evento(EstadoCompartilhado& st, const EventoCmd& ev);
